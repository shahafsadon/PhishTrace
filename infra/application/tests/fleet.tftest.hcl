# Offline contract test. Only the child module is planned, using synthetic references.
mock_provider "aws" {
  mock_resource "aws_cloudwatch_metric_alarm" {
    override_during = plan
  }
}

run "two_private_targets" {
  command = plan
  module {
    source = "./fleet"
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
