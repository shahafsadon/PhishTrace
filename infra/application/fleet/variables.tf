variable "cache_mode" {
  type    = string
  default = "off"
}

variable "network" {
  type = object({
    vpc_id               = string
    private_subnet_ids   = list(string)
    public_subnet_ids    = list(string)
    application_group_id = string
    alb_group_id         = string
  })
}

variable "database" {
  type = object({
    host               = string
    port               = number
    name               = string
    runtime_secret_arn = string
  })
}

variable "ami" { type = string }
variable "image" { type = string }
variable "repository_arn" { type = string }

locals {
  name = "phishtrace-demo"
}

output "deployment" {
  value = {
    asg          = aws_autoscaling_group.app.name
    alb          = aws_lb.internal.dns_name
    target_group = aws_lb_target_group.app.arn
  }
}
