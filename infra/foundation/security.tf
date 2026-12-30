# Lock down the default group belonging to this new VPC only.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${local.name}-unused" }
}

resource "aws_security_group" "database" {
  name        = "${local.name}-database"
  description = "Private PostgreSQL"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${local.name}-database" }
}

resource "aws_security_group" "application" {
  count       = var.enable_application_network ? 1 : 0
  name        = "${local.name}-application"
  description = "Application instances and SSM forwarding hosts"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${local.name}-application" }
}

resource "aws_security_group" "alb" {
  count       = var.enable_application_network ? 1 : 0
  name        = "${local.name}-alb"
  description = "Internal application load balancer"
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "${local.name}-alb" }
}

# Separate rules avoid a dependency cycle between the ALB and EC2 groups.
locals {
  flows = var.enable_application_network ? {
    tunnel   = { source = aws_security_group.application[0].id, target = aws_security_group.alb[0].id, port = 80 }
    targets  = { source = aws_security_group.alb[0].id, target = aws_security_group.application[0].id, port = 8000 }
    postgres = { source = aws_security_group.application[0].id, target = aws_security_group.database.id, port = 5432 }
  } : {}
}

resource "aws_vpc_security_group_ingress_rule" "service" {
  for_each = local.flows

  security_group_id            = each.value.target
  referenced_security_group_id = each.value.source
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
  description                  = "Accept ${each.key} traffic"
}

resource "aws_vpc_security_group_egress_rule" "service" {
  for_each = local.flows

  security_group_id            = each.value.source
  referenced_security_group_id = each.value.target
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
  description                  = "Send ${each.key} traffic"
}

resource "aws_vpc_security_group_egress_rule" "https" {
  count             = var.enable_application_network ? 1 : 0
  security_group_id = aws_security_group.application[0].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  description       = "HTTPS for packages, SSM, ECR, secrets and monitoring"
}
