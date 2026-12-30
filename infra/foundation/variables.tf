variable "availability_zones" {
  description = "Two distinct eu-north-1 zones for the database subnet group and matching application subnets."
  type        = list(string)
  default     = ["eu-north-1a", "eu-north-1b"]

  validation {
    condition = length(distinct(var.availability_zones)) == 2 && length(var.availability_zones) == 2 && alltrue([
      for az in var.availability_zones : can(regex("^eu-north-1[a-z]$", az))
    ])
    error_message = "Choose exactly two distinct Stockholm availability zones."
  }
}

variable "enable_application_network" {
  description = "Add application networking and the empty runtime secret. Leave off for private database preparation."
  type        = bool
  default     = false
}

locals {
  name       = "phishtrace-demo"
  zones      = { for index, zone in var.availability_zones : tostring(index) => zone }
  live_zones = var.enable_application_network ? local.zones : {}
}
