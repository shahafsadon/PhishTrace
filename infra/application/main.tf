variable "cache_mode" {
  description = "off, prepare (cache only), or enabled (roll out a cache-aware image)."
  type        = string
  default     = "off"
  validation {
    condition     = contains(["off", "prepare", "enabled"], var.cache_mode) && (var.cache_mode == "off" || var.image_digest != null)
    error_message = "Use off, prepare or enabled. Caching requires a deployed fleet."
  }
}

variable "image_digest" {
  description = "Verified Linux AMD64 ECR digest. Null selects only the registry."
  type        = string
  default     = null
  validation {
    condition     = var.image_digest == null || can(regex("^sha256:[0-9a-f]{64}$", var.image_digest))
    error_message = "Use a full sha256 image digest."
  }
}

locals {
  deploy = var.image_digest != null
}

data "terraform_remote_state" "foundation" {
  count   = local.deploy ? 1 : 0
  backend = "local"
  config  = { path = "../foundation/terraform.tfstate" }

  lifecycle {
    postcondition {
      condition     = length(self.outputs.network.public_subnet_ids) == 2 && self.outputs.database.runtime_secret_arn != null
      error_message = "Finish the live network stage in the foundation default workspace first."
    }
  }
}

# Look up an existing release. Never create a launch template from a mutable tag.
data "aws_ecr_image" "release" {
  count           = local.deploy ? 1 : 0
  repository_name = aws_ecr_repository.application.name
  image_digest    = var.image_digest
}

data "aws_ssm_parameter" "al2023" {
  count           = local.deploy ? 1 : 0
  name            = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
  with_decryption = false
}

module "fleet" {
  count          = local.deploy ? 1 : 0
  source         = "./fleet"
  network        = data.terraform_remote_state.foundation[0].outputs.network
  database       = data.terraform_remote_state.foundation[0].outputs.database
  ami            = data.aws_ssm_parameter.al2023[0].value
  image          = "${aws_ecr_repository.application.repository_url}@${data.aws_ecr_image.release[0].image_digest}"
  repository_arn = aws_ecr_repository.application.arn
  cache_mode     = var.cache_mode
}

output "deployment" {
  description = "Operator references for SSM forwarding and target checks."
  sensitive   = true
  value       = one(module.fleet[*].deployment)
}
