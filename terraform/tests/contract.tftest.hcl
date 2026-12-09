# Added in Phase 2C-1. Every run is a plan against a mocked AWS provider: no credentials, no AWS calls.
# These cases check configuration invariants only. They do not show IAM enforcement, connectivity,
# model availability or a successful deployment.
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
override_resource {
  target          = aws_vpc_endpoint.runtime
  override_during = plan
  values          = { id = "vpce-0123456789abcdef4" }
}

run "exact_supported_model" {
  command = plan
  assert {
    condition     = output.review_target.model_id == "amazon.titan-embed-text-v2:0"
    error_message = "The review target must carry the one supported model ID."
  }
  assert {
    condition     = length(jsondecode(aws_vpc_endpoint.runtime.policy).Statement) == 1
    error_message = "The endpoint policy must hold one statement."
  }
  assert {
    condition     = jsondecode(aws_vpc_endpoint.runtime.policy).Statement[0].Effect == "Allow" && jsondecode(aws_vpc_endpoint.runtime.policy).Statement[0].Action == "bedrock:InvokeModel"
    error_message = "The endpoint policy must allow InvokeModel only."
  }
  assert {
    condition     = jsondecode(aws_vpc_endpoint.runtime.policy).Statement[0].Principal.AWS == "arn:aws:iam::123456789012:role/portfolio-demo-workload"
    error_message = "The endpoint policy must name the dedicated workload role."
  }
  assert {
    condition     = jsondecode(aws_vpc_endpoint.runtime.policy).Statement[0].Resource == "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.titan-embed-text-v2:0"
    error_message = "The endpoint policy must name the one supported model ARN."
  }
}

run "role_policy_boundary" {
  command = plan
  assert {
    condition     = length(jsondecode(aws_iam_role_policy.invoke.policy).Statement) == 2
    error_message = "The role policy must hold one allow and one deny statement."
  }
  assert {
    condition     = alltrue([for s in jsondecode(aws_iam_role_policy.invoke.policy).Statement : s.Action == "bedrock:InvokeModel" && s.Resource == "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.titan-embed-text-v2:0"])
    error_message = "Both role statements must cover InvokeModel on the one supported model ARN."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.invoke.policy).Statement[0].Effect == "Allow" && jsondecode(aws_iam_role_policy.invoke.policy).Statement[0].Condition.StringEquals["aws:SourceVpce"] == "vpce-0123456789abcdef4" && jsondecode(aws_iam_role_policy.invoke.policy).Statement[0].Condition.StringEquals["aws:RequestedRegion"] == "ap-northeast-1"
    error_message = "The allow statement must be conditioned on this endpoint and Region."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.invoke.policy).Statement[1].Effect == "Deny" && jsondecode(aws_iam_role_policy.invoke.policy).Statement[1].Condition.StringNotEquals["aws:SourceVpce"] == "vpce-0123456789abcdef4"
    error_message = "The deny statement must apply away from this endpoint."
  }
  assert {
    condition     = aws_iam_role_policy.invoke.role == "portfolio-demo-workload"
    error_message = "The inline policy must attach to the caller-supplied role."
  }
}

run "endpoint_network_boundary" {
  command = plan
  assert {
    condition     = aws_vpc_endpoint.runtime.vpc_id == "vpc-0123456789abcdef0" && aws_vpc_endpoint.runtime.ip_address_type == "ipv4" && length(aws_vpc_endpoint.runtime.subnet_ids) == 2
    error_message = "The endpoint must sit in the selected VPC and subnets with IPv4 addressing."
  }
  assert {
    condition     = length(aws_security_group.endpoint.ingress) == 1 && alltrue([for r in aws_security_group.endpoint.ingress : r.protocol == "tcp" && r.from_port == 443 && r.to_port == 443 && contains(r.security_groups, "sg-0123456789abcdef1")])
    error_message = "The endpoint group must admit TCP 443 from the workload group only."
  }
  assert {
    condition     = length(aws_security_group.endpoint.egress) == 0
    error_message = "The endpoint group must have no outbound rules."
  }
}

run "reject_empty_model" {
  command = plan
  variables {
    model_id = ""
  }
  expect_failures = [var.model_id]
}

run "reject_free_text_model" {
  command = plan
  variables {
    model_id = "not a model id"
  }
  expect_failures = [var.model_id]
}

run "reject_partial_wildcard" {
  command = plan
  variables {
    model_id = "amazon.titan-*"
  }
  expect_failures = [var.model_id]
}

run "reject_version_wildcard" {
  command = plan
  variables {
    model_id = "amazon.titan-embed-text-v2:*"
  }
  expect_failures = [var.model_id]
}

run "reject_foundation_model_arn" {
  command = plan
  variables {
    model_id = "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.titan-embed-text-v2:0"
  }
  expect_failures = [var.model_id]
}

run "reject_inference_profile_arn" {
  command = plan
  variables {
    model_id = "arn:aws:bedrock:ap-northeast-1:123456789012:inference-profile/sample"
  }
  expect_failures = [var.model_id]
}

run "reject_geographic_profile" {
  command = plan
  variables {
    model_id = "us.anthropic.claude-example-v1:0"
  }
  expect_failures = [var.model_id]
}

run "reject_geographic_profile_of_supported_model" {
  command = plan
  variables {
    model_id = "us.amazon.titan-embed-text-v2:0"
  }
  expect_failures = [var.model_id]
}

run "reject_global_profile" {
  command = plan
  variables {
    model_id = "global.anthropic.claude-example-v1:0"
  }
  expect_failures = [var.model_id]
}

run "reject_other_model" {
  command = plan
  variables {
    model_id = "anthropic.claude-example-v1:0"
  }
  expect_failures = [var.model_id]
}

run "reject_single_subnet" {
  command = plan
  variables {
    subnet_ids = ["subnet-0123456789abcde10"]
  }
  expect_failures = [var.subnet_ids]
}

run "reject_other_partition" {
  command = plan
  override_data {
    target = data.aws_partition.current
    values = { partition = "aws-cn" }
  }
  expect_failures = [aws_vpc_endpoint.runtime]
}

run "reject_vpc_without_dns_hostnames" {
  command = plan
  override_data {
    target = data.aws_vpc.customer
    values = { enable_dns_hostnames = false, enable_dns_support = true, id = "vpc-0123456789abcdef0" }
  }
  expect_failures = [aws_vpc_endpoint.runtime]
}

run "reject_workload_group_in_other_vpc" {
  command = plan
  override_data {
    target = data.aws_security_group.workload
    values = { vpc_id = "vpc-0fedcba9876543210", id = "sg-0123456789abcdef1" }
  }
  expect_failures = [aws_vpc_endpoint.runtime]
}

run "reject_subnet_in_other_vpc" {
  command = plan
  override_data {
    target = data.aws_subnet.selected["subnet-0123456789abcde20"]
    values = { availability_zone_id = "apne1-az4", vpc_id = "vpc-0fedcba9876543210" }
  }
  expect_failures = [aws_vpc_endpoint.runtime]
}
