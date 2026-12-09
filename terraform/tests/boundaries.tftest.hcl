mock_provider "aws" {
  override_during = plan
}

variables {
  region                     = "ap-northeast-1"
  vpc_id                     = "vpc-0123456789abcdef0"
  subnet_ids                 = ["subnet-0123456789abcde10", "subnet-0123456789abcde20"]
  workload_security_group_id = "sg-0123456789abcdef1"
  workload_role_name         = "portfolio-demo-workload"
  model_id                   = "amazon.titan-embed-text-v2:0"
}

override_data {
  target = data.aws_partition.current
  values = { partition = "aws" }
}
override_data {
  target = data.aws_vpc.customer
  values = { enable_dns_hostnames = true, enable_dns_support = true, id = "vpc-0123456789abcdef0" }
}
override_data {
  target = data.aws_security_group.workload
  values = { vpc_id = "vpc-0123456789abcdef0", id = "sg-0123456789abcdef1" }
}
override_data {
  target = data.aws_subnet.selected["subnet-0123456789abcde10"]
  values = { availability_zone_id = "apne1-az1", vpc_id = "vpc-0123456789abcdef0" }
}
override_data {
  target = data.aws_subnet.selected["subnet-0123456789abcde20"]
  values = { availability_zone_id = "apne1-az4", vpc_id = "vpc-0123456789abcdef0" }
}
override_data {
  target = data.aws_iam_role.workload
  values = { arn = "arn:aws:iam::123456789012:role/portfolio-demo-workload", name = "portfolio-demo-workload" }
}

run "private_runtime_only" {
  command = plan
  assert {
    condition     = aws_vpc_endpoint.runtime.private_dns_enabled && aws_vpc_endpoint.runtime.vpc_endpoint_type == "Interface" && aws_vpc_endpoint.runtime.service_name == "com.amazonaws.ap-northeast-1.bedrock-runtime"
    error_message = "The configured interface must serve the private regional runtime hostname."
  }
  assert {
    condition     = jsondecode(aws_vpc_endpoint.runtime.policy).Statement[0].Resource == "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.titan-embed-text-v2:0"
    error_message = "The endpoint policy must name one model."
  }
}

run "reject_direct_model_wildcard" {
  command = plan
  variables { model_id = "*" }
  expect_failures = [var.model_id]
}

run "reject_shared_az" {
  command = plan
  override_data {
    target = data.aws_subnet.selected["subnet-0123456789abcde20"]
    values = { availability_zone_id = "apne1-az1", vpc_id = "vpc-0123456789abcdef0" }
  }
  expect_failures = [aws_vpc_endpoint.runtime]
}
