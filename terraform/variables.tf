variable "region" {
  description = "Commercial AWS Region where the selected model supports direct regional invocation."
  type        = string
}

variable "vpc_id" {
  description = "Existing customer VPC. Use private subnets selected by the network owner."
  type        = string
}

variable "subnet_ids" {
  description = "At least two consumer subnets in separate supported Availability Zones."
  type        = set(string)
  validation {
    condition     = length(var.subnet_ids) >= 2
    error_message = "Two or more distinct subnet IDs are required."
  }
}

variable "workload_security_group_id" {
  description = "Security group actually attached to the calling workload or node ENI."
  type        = string
}

variable "workload_role_name" {
  description = "Name of an existing dedicated customer role. Its trust is managed outside this module."
  type        = string
}

variable "model_id" {
  description = "The one model ID this release supports, matched exactly. No other model, inference profile, ARN or wildcard."
  type        = string
  validation {
    condition     = var.model_id == "amazon.titan-embed-text-v2:0"
    error_message = "This release supports exactly amazon.titan-embed-text-v2:0."
  }
}
