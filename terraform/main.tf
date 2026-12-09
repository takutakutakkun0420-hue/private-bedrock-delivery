terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.84, < 7.0"
    }
  }
}

provider "aws" {
  region = var.region
}

data "aws_partition" "current" {}
data "aws_vpc" "customer" {
  id = var.vpc_id
}
data "aws_security_group" "workload" {
  id = var.workload_security_group_id
}
data "aws_subnet" "selected" {
  for_each = var.subnet_ids
  id       = each.value
}
data "aws_iam_role" "workload" {
  name = var.workload_role_name
}

locals {
  model_arn = "arn:aws:bedrock:${var.region}::foundation-model/${var.model_id}"
}

resource "aws_security_group" "endpoint" {
  name_prefix = "bedrock-runtime-"
  description = "TLS from the customer workload to the Bedrock Runtime interface endpoint"
  vpc_id      = data.aws_vpc.customer.id

  ingress {
    description     = "TLS from the workload ENI security group"
    protocol        = "tcp"
    from_port       = 443
    to_port         = 443
    security_groups = [data.aws_security_group.workload.id]
  }

  egress = []

  tags = { Name = "private-bedrock-runtime" }
}

resource "aws_vpc_endpoint" "runtime" {
  vpc_id              = data.aws_vpc.customer.id
  service_name        = "com.amazonaws.${var.region}.bedrock-runtime"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = var.subnet_ids
  security_group_ids  = [aws_security_group.endpoint.id]
  private_dns_enabled = true
  ip_address_type     = "ipv4"
  policy = templatefile("${path.module}/policies/endpoint.json.tftpl", {
    role_arn  = data.aws_iam_role.workload.arn
    model_arn = local.model_arn
  })
  tags = { Name = "private-bedrock-runtime" }

  lifecycle {
    precondition {
      condition     = data.aws_partition.current.partition == "aws"
      error_message = "This sample uses commercial AWS service names and ARN formats."
    }
    precondition {
      condition     = data.aws_vpc.customer.enable_dns_support && data.aws_vpc.customer.enable_dns_hostnames
      error_message = "Customer VPC needs both DNS resolution and DNS hostnames."
    }
    precondition {
      condition     = data.aws_security_group.workload.vpc_id == data.aws_vpc.customer.id && alltrue([for s in data.aws_subnet.selected : s.vpc_id == data.aws_vpc.customer.id])
      error_message = "All subnets and the workload security group must belong to the selected VPC."
    }
    precondition {
      condition     = length(distinct([for s in data.aws_subnet.selected : s.availability_zone_id])) == length(var.subnet_ids)
      error_message = "Provide one subnet per distinct Availability Zone."
    }
  }
}

resource "aws_iam_role_policy" "invoke" {
  name = "private-bedrock-invoke-${aws_vpc_endpoint.runtime.id}"
  role = data.aws_iam_role.workload.name
  policy = templatefile("${path.module}/policies/role.json.tftpl", {
    model_arn   = local.model_arn
    endpoint_id = aws_vpc_endpoint.runtime.id
    region      = var.region
  })
}

output "review_target" {
  description = "Inputs for release acceptance; deployment intent, not a probe result."
  value = {
    region              = var.region
    vpc_id              = data.aws_vpc.customer.id
    endpoint_id         = aws_vpc_endpoint.runtime.id
    source_sg           = data.aws_security_group.workload.id
    endpoint_sg         = aws_security_group.endpoint.id
    workload_role_arn   = data.aws_iam_role.workload.arn
    model_id            = var.model_id
    expected_subnet_ids = sort(tolist(var.subnet_ids))
  }
}
