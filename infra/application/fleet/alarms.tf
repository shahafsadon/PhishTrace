locals {
  alb_dimensions = { LoadBalancer = aws_lb.internal.arn_suffix }
  target_dimensions = merge(local.alb_dimensions, {
    TargetGroup = aws_lb_target_group.app.arn_suffix
  })
  host_dimensions = { AutoScalingGroupName = aws_autoscaling_group.app.name }
  db_dimensions   = { DBInstanceIdentifier = split(".", var.database.host)[0] }

  # Use the ASG maximum to detect one busy or impaired host after any replacement.
  thresholds = {
    # The ALB can return 502 before the application receives a request.
    alb-5xx = {
      description = "Three or more ALB-generated 5xx responses in a minute. Check target health and connectivity."
      namespace   = "AWS/ApplicationELB", dimensions = local.alb_dimensions
      metric      = "HTTPCode_ELB_5XX_Count", stat = "Sum", comparison = "GreaterThanOrEqualToThreshold"
      threshold   = 3, period = 60, periods = 1, breaches = 1, missing = "notBreaching"
    }
    reduced-capacity = {
      description = "At least one target is missing or unready. Check registration and readiness."
      namespace   = "AWS/ApplicationELB", dimensions = local.target_dimensions
      metric      = "HealthyHostCount", stat = "Minimum", comparison = "LessThanThreshold"
      threshold   = 2, period = 60, periods = 3, breaches = 2, missing = "missing"
    }
    no-healthy-targets = {
      description = "No healthy targets or lost health telemetry. Inspect the target group and database."
      namespace   = "AWS/ApplicationELB", dimensions = local.target_dimensions
      metric      = "HealthyHostCount", stat = "Maximum", comparison = "LessThanThreshold"
      threshold   = 1, period = 60, periods = 2, breaches = 2, missing = "breaching"
    }
    high-cpu = {
      description = "Sustained peak CPU across the fleet. Compare both instances and credit balances."
      namespace   = "AWS/EC2", dimensions = local.host_dimensions
      metric      = "CPUUtilization", stat = "Maximum", comparison = "GreaterThanOrEqualToThreshold"
      threshold   = 80, period = 300, periods = 3, breaches = 3, missing = "missing"
    }
    status-check = {
      description = "EC2 instance or system check failed. Inspect individual status checks."
      namespace   = "AWS/EC2", dimensions = local.host_dimensions
      metric      = "StatusCheckFailed", stat = "Maximum", comparison = "GreaterThanOrEqualToThreshold"
      threshold   = 1, period = 60, periods = 3, breaches = 2, missing = "missing"
    }
    low-storage = {
      description = "Under 4 GiB free on the 20 GiB database. Review growth and retention."
      namespace   = "AWS/RDS", dimensions = local.db_dimensions
      metric      = "FreeStorageSpace", stat = "Minimum", comparison = "LessThanThreshold"
      threshold   = 4 * 1024 * 1024 * 1024, period = 300, periods = 3, breaches = 2, missing = "missing"
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "threshold" {
  for_each = local.thresholds

  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = each.value.description
  namespace           = each.value.namespace
  dimensions          = each.value.dimensions
  metric_name         = each.value.metric
  statistic           = each.value.stat
  comparison_operator = each.value.comparison
  threshold           = each.value.threshold
  period              = each.value.period
  evaluation_periods  = each.value.periods
  datapoints_to_alarm = each.value.breaches
  treat_missing_data  = each.value.missing
  actions_enabled     = false
}

resource "aws_cloudwatch_metric_alarm" "error_rate" {
  alarm_name          = "${local.name}-target-5xx-rate"
  alarm_description   = "Target 5xx rate at least 5% with 20 or more requests per five minutes. Check application errors."
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 5
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  treat_missing_data  = "notBreaching"
  actions_enabled     = false

  metric_query {
    id          = "rate"
    expression  = "IF(requests >= 20, 100 * errors / requests, 0)"
    label       = "Target 5xx (%)"
    return_data = true
  }

  dynamic "metric_query" {
    for_each = { errors = "HTTPCode_Target_5XX_Count", requests = "RequestCount" }
    content {
      id          = metric_query.key
      return_data = false
      metric {
        namespace   = "AWS/ApplicationELB"
        dimensions  = local.target_dimensions
        metric_name = metric_query.value
        period      = 300
        stat        = "Sum"
      }
    }
  }
}
