resource "aws_db_subnet_group" "database" {
  name       = local.name
  subnet_ids = values(aws_subnet.private)[*].id
  tags       = { Name = "${local.name}-database" }
}

resource "aws_db_instance" "postgres" {
  identifier     = "${local.name}-postgres"
  engine         = "postgres"
  engine_version = "17"
  instance_class = "db.t4g.micro"
  db_name        = "phishtrace"
  username       = "phishtrace_admin"

  manage_master_user_password = true
  storage_type                = "gp3"
  allocated_storage           = 20
  storage_encrypted           = true
  multi_az                    = false
  publicly_accessible         = false
  db_subnet_group_name        = aws_db_subnet_group.database.name
  vpc_security_group_ids      = [aws_security_group.database.id]

  # Disposable synthetic data only. Destroy leaves no billable database backups.
  backup_retention_period  = 0
  delete_automated_backups = true
  skip_final_snapshot      = true
  deletion_protection      = false

  tags = { Name = "${local.name}-postgres" }
}

# The operator creates the DB login and sets the secret value outside Terraform.
# A generated suffix avoids collisions while a previous demo secret is being deleted.
resource "aws_secretsmanager_secret" "runtime" {
  count                   = var.enable_application_network ? 1 : 0
  name_prefix             = "${local.name}-runtime-"
  description             = "Restricted PostgreSQL login for the PhishTrace demo"
  recovery_window_in_days = 0
  tags                    = { Name = "${local.name}-runtime" }
}
