# This root can be planned before the VPC exists. A null digest keeps the root in registry-only mode.
resource "aws_ecr_repository" "application" {
  name                 = "phishtrace-demo"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = { Name = "phishtrace-demo" }
}

output "repository_url" {
  description = "Private push and pull destination for the approved release."
  value       = aws_ecr_repository.application.repository_url
  sensitive   = true
}
