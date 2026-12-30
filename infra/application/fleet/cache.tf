locals {
  cache_count = var.cache_mode == "off" ? 0 : 1
  use_cache   = var.cache_mode == "enabled"
  cache_name  = "${local.name}-stats"
}

resource "aws_security_group" "cache" {
  count       = local.cache_count
  name        = local.cache_name
  description = "Private Valkey statistics cache"
  vpc_id      = var.network.vpc_id
  tags        = { Name = local.cache_name }
}

# The client uses the primary for both reads and writes.
resource "aws_vpc_security_group_ingress_rule" "cache" {
  count                        = local.cache_count
  security_group_id            = aws_security_group.cache[0].id
  referenced_security_group_id = var.network.application_group_id
  ip_protocol                  = "tcp"
  from_port                    = 6379
  to_port                      = 6379
}

resource "aws_vpc_security_group_egress_rule" "cache" {
  count                        = local.cache_count
  security_group_id            = var.network.application_group_id
  referenced_security_group_id = aws_security_group.cache[0].id
  ip_protocol                  = "tcp"
  from_port                    = 6379
  to_port                      = 6379
}

resource "aws_secretsmanager_secret" "cache" {
  count                   = local.cache_count
  name_prefix             = "${local.cache_name}-"
  recovery_window_in_days = 0
}

ephemeral "aws_secretsmanager_random_password" "cache" {
  count               = local.cache_count
  password_length     = 40
  exclude_punctuation = true
}

resource "aws_secretsmanager_secret_version" "cache" {
  count                    = local.cache_count
  secret_id                = aws_secretsmanager_secret.cache[0].id
  secret_string_wo         = ephemeral.aws_secretsmanager_random_password.cache[0].random_password
  secret_string_wo_version = 1
}

# Read the persisted version so a retry after partial provisioning reuses the same login.
ephemeral "aws_secretsmanager_secret_version" "cache" {
  count      = local.cache_count
  secret_id  = aws_secretsmanager_secret.cache[0].id
  version_id = aws_secretsmanager_secret_version.cache[0].version_id
}

resource "aws_elasticache_user" "stats" {
  count                = local.cache_count
  user_id              = local.cache_name
  user_name            = local.cache_name
  engine               = "valkey"
  passwords_wo         = ephemeral.aws_secretsmanager_secret_version.cache[0].secret_string
  passwords_wo_version = 1
  access_string        = "on ~phishtrace:stats:v1 -@all +get +set +del +eval +ping +cluster|slots +command"
}

resource "aws_elasticache_user_group" "stats" {
  count         = local.cache_count
  engine        = "valkey"
  user_group_id = local.cache_name
  user_ids      = [aws_elasticache_user.stats[0].user_id]
}

resource "aws_elasticache_subnet_group" "stats" {
  count      = local.cache_count
  name       = local.cache_name
  subnet_ids = var.network.private_subnet_ids
}

# One disposable primary. A cache outage sends statistics reads to PostgreSQL.
resource "aws_elasticache_replication_group" "stats" {
  count                      = local.cache_count
  replication_group_id       = local.cache_name
  description                = "PhishTrace shared statistics"
  engine                     = "valkey"
  engine_version             = "8.2"
  node_type                  = "cache.t4g.micro"
  cluster_mode               = "disabled"
  num_cache_clusters         = 1
  automatic_failover_enabled = false
  multi_az_enabled           = false
  port                       = 6379
  subnet_group_name          = aws_elasticache_subnet_group.stats[0].name
  security_group_ids         = [aws_security_group.cache[0].id]
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  transit_encryption_mode    = "required"
  user_group_ids             = [aws_elasticache_user_group.stats[0].user_group_id]
  snapshot_retention_limit   = 0
}
