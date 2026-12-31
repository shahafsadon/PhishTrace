# Offline contract test. Only the child module is planned, using synthetic references.
mock_provider "aws" {
  mock_resource "aws_cloudwatch_metric_alarm" {
    override_during = plan
  }
}

override_resource {
  target          = aws_cloudwatch_log_group.app
  override_during = plan
  values          = { arn = "arn:aws:logs:eu-north-1:000000000000:log-group:synthetic" }
}

override_resource {
  target          = aws_elasticache_replication_group.stats
  override_during = plan
  values = {
    primary_endpoint_address = "cache.example.invalid"
  }
}

override_resource {
  target          = aws_secretsmanager_secret.cache
  override_during = plan
  values          = { arn = "arn:aws:secretsmanager:eu-north-1:000000000000:secret:synthetic" }
}

override_resource {
  target          = aws_lb.internal
  override_during = plan
  values = {
    arn        = "arn:aws:elasticloadbalancing:eu-north-1:000000000000:loadbalancer/app/example/123"
    arn_suffix = "app/example/123"
  }
}
override_resource {
  target          = aws_lb_target_group.app
  override_during = plan
  values = {
    arn        = "arn:aws:elasticloadbalancing:eu-north-1:000000000000:targetgroup/example/456"
    arn_suffix = "targetgroup/example/456"
  }
}

variables {
  # Isolate this baseline from the operator's ignored cache.auto.tfvars.
  cache_mode = "off"
  network = {
    vpc_id               = "vpc-test"
    public_subnet_ids    = ["subnet-a", "subnet-b"]
    private_subnet_ids   = ["subnet-c", "subnet-d"]
    application_group_id = "sg-app"
    alb_group_id         = "sg-alb"
  }
  database = {
    host               = "postgres.example.invalid"
    port               = 5432
    name               = "phishtrace"
    runtime_secret_arn = "test-runtime-secret"
  }
  ami            = "ami-test"
  image          = "registry.example.invalid/phishtrace@sha256:${format("%064x", 1)}"
  repository_arn = "test-repo"
}

run "two_private_targets" {
  command = plan
  module {
    source = "./fleet"
  }

  assert {
    condition     = length(aws_autoscaling_group.app.instance_refresh) == 0
    error_message = "Changing the template must not automatically replace the serving hosts."
  }
  assert {
    condition     = length(aws_elasticache_replication_group.stats) == 0 && !strcontains(base64decode(aws_launch_template.app.user_data), "CACHE_HOST")
    error_message = "Off mode must omit the cache and its client settings."
  }

  assert {
    condition     = aws_autoscaling_group.app.min_size == 2 && aws_autoscaling_group.app.max_size == 2 && aws_autoscaling_group.app.desired_capacity == 2 && length(aws_autoscaling_group.app.vpc_zone_identifier) == 2
    error_message = "Expected two instances across two subnets."
  }
  assert {
    condition     = aws_lb.internal.internal && aws_lb_target_group.app.health_check[0].path == "/health/ready" && aws_autoscaling_group.app.health_check_type == "EC2"
    error_message = "Keep database readiness independent of host recovery."
  }
  assert {
    condition     = aws_launch_template.app.metadata_options[0].http_tokens == "required" && tobool(one(aws_launch_template.app.block_device_mappings).ebs[0].encrypted) && aws_launch_template.app.instance_type == "t3.small"
    error_message = "Unexpected instance configuration."
  }

  assert {
    condition = (
      length(aws_cloudwatch_metric_alarm.threshold) == 6 &&
      alltrue([for alarm in aws_cloudwatch_metric_alarm.threshold : !alarm.actions_enabled]) &&
      !aws_cloudwatch_metric_alarm.error_rate.actions_enabled &&
      length(aws_cloudwatch_metric_alarm.error_rate.metric_query) == 3 &&
      aws_cloudwatch_metric_alarm.threshold["status-check"].dimensions["AutoScalingGroupName"] == aws_autoscaling_group.app.name &&
      aws_cloudwatch_metric_alarm.threshold["low-storage"].dimensions["DBInstanceIdentifier"] == "postgres"
    )
    error_message = "Expected seven passive alarms scoped to this deployment."
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].metric_name == "HTTPCode_ELB_5XX_Count" &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].dimensions == tomap({ LoadBalancer = "app/example/123" }) &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].statistic == "Sum" &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].comparison_operator == "GreaterThanOrEqualToThreshold" &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].threshold == 3 &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].period == 60 &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].evaluation_periods == 1 &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].datapoints_to_alarm == 1 &&
      aws_cloudwatch_metric_alarm.threshold["alb-5xx"].treat_missing_data == "notBreaching"
    )
    error_message = "Catch short ALB error bursts independently of the target error rate."
  }

  assert {
    condition = (
      length(jsondecode(aws_cloudwatch_dashboard.operations.dashboard_body).widgets) == 20 &&
      length(jsondecode(aws_cloudwatch_dashboard.operations.dashboard_body).widgets[0].properties.alarms) == 7 &&
      alltrue([for w in jsondecode(aws_cloudwatch_dashboard.operations.dashboard_body).widgets :
        w.width == 12 && w.height == 11 && w.properties.widgetOptions.rowsPerPage == 1 &&
        w.properties.widgetOptions.widgetsPerRow == length(w.properties.metrics) if w.type == "explorer"
      ]) &&
      strcontains(aws_cloudwatch_dashboard.operations.dashboard_body, "targetgroup/example/456") &&
      strcontains(aws_cloudwatch_dashboard.operations.dashboard_body, "app/example/123") &&
      !strcontains(aws_cloudwatch_dashboard.operations.dashboard_body, "@message")
    )
    error_message = "Check dashboard widgets, live dimensions and log field selection."
  }
}

run "prepare_cache" {
  command = plan
  module { source = "./fleet" }
  variables { cache_mode = "prepare" }

  assert {
    condition = (
      length(aws_elasticache_replication_group.stats) == 1 &&
      aws_elasticache_replication_group.stats[0].engine == "valkey" &&
      aws_elasticache_replication_group.stats[0].engine_version == "8.2" &&
      aws_elasticache_replication_group.stats[0].node_type == "cache.t4g.micro" &&
      aws_elasticache_replication_group.stats[0].cluster_mode == "disabled" &&
      aws_elasticache_replication_group.stats[0].num_cache_clusters == 1 &&
      aws_elasticache_replication_group.stats[0].transit_encryption_enabled &&
      aws_elasticache_replication_group.stats[0].transit_encryption_mode == "required" &&
      aws_elasticache_replication_group.stats[0].at_rest_encryption_enabled &&
      one(aws_elasticache_replication_group.stats[0].user_group_ids) == aws_elasticache_user_group.stats[0].user_group_id &&
      aws_elasticache_replication_group.stats[0].subnet_group_name == aws_elasticache_subnet_group.stats[0].name &&
      toset(aws_elasticache_subnet_group.stats[0].subnet_ids) == toset(var.network.private_subnet_ids) &&
      aws_vpc_security_group_ingress_rule.cache[0].referenced_security_group_id == var.network.application_group_id &&
      aws_vpc_security_group_ingress_rule.cache[0].from_port == 6379 &&
      !strcontains(base64decode(aws_launch_template.app.user_data), "CACHE_HOST") &&
      !strcontains(aws_iam_role_policy.app.policy, "ReadStatsLogin") &&
      length(jsondecode(aws_cloudwatch_dashboard.operations.dashboard_body).widgets) == 23 &&
      jsondecode(aws_cloudwatch_dashboard.operations.dashboard_body).widgets[22].properties.metrics[0] ==
      ["AWS/ElastiCache", "GetTypeCmdsLatency", "CacheClusterId", "phishtrace-demo-stats-001", "CacheNodeId", "0001"]
    )
    error_message = "Preparation must provision private Valkey and metrics without activating clients."
  }
}

run "enable_cache" {
  command = plan
  module { source = "./fleet" }
  variables { cache_mode = "enabled" }

  assert {
    condition     = length(aws_autoscaling_group.app.instance_refresh) == 0
    error_message = "Cache activation must wait for explicit, readiness-gated replacements."
  }

  assert {
    condition = (
      strcontains(base64decode(aws_launch_template.app.user_data), "cache.example.invalid") &&
      strcontains(base64decode(aws_launch_template.app.user_data), "CACHE_PASSWORD_FILE=/run/cache-password") &&
      strcontains(aws_iam_role_policy.app.policy, "ReadStatsLogin") &&
      strcontains(aws_elasticache_user.stats[0].access_string, "~phishtrace:stats:v1")
    )
    error_message = "Only activation supplies a private endpoint and restricted secret read."
  }
}
