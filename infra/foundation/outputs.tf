output "network" {
  description = "Network references for the application. Public subnets and application groups require live mode."
  sensitive   = true
  value = {
    vpc_id               = aws_vpc.main.id
    private_subnet_ids   = values(aws_subnet.private)[*].id
    public_subnet_ids    = values(aws_subnet.public)[*].id
    application_group_id = one(aws_security_group.application[*].id)
    alb_group_id         = one(aws_security_group.alb[*].id)
  }
}

output "database" {
  description = "PostgreSQL connection metadata only. The operator resolves master secret metadata via RDS."
  sensitive   = true
  value = {
    host               = aws_db_instance.postgres.address
    port               = aws_db_instance.postgres.port
    name               = aws_db_instance.postgres.db_name
    runtime_secret_arn = one(aws_secretsmanager_secret.runtime[*].arn)
  }
}
