locals {
  region        = "eu-north-1"
  alb           = ["LoadBalancer", local.alb_dimensions.LoadBalancer]
  target        = concat(local.alb, ["TargetGroup", local.target_dimensions.TargetGroup])
  alb_namespace = "AWS/ApplicationELB"

  sections = {
    "2"  = "PhishTrace • EC2 health and capacity"
    "26" = "Internal ALB • traffic and outcomes"
    "40" = "PostgreSQL • load and headroom"
    "48" = "Application • request investigation"
  }

  # Explorer resolves propagated tags at display time, including new ASG members.
  hosts = [
    { title = "EC2 Status Check Failures (0 or 1)", metrics = ["StatusCheckFailed"], stat = "Maximum", period = 60 },
    { title = "CPU Utilization (%)", metrics = ["CPUUtilization"], stat = "Average", period = 300 },
    { title = "CPU Credit Balance (credits)", metrics = ["CPUCreditBalance"], stat = "Minimum", period = 300 },
    { title = "Network In / Out (bytes per 5 min)", metrics = ["NetworkIn", "NetworkOut"], stat = "Sum", period = 300 }
  ]

  traffic = [
    {
      title   = "Requests routed per minute"
      metrics = [concat([local.alb_namespace, "RequestCount"], local.alb, [{ stat = "Sum", label = "Requests" }])]
    },
    {
      title = "Registered target health (hosts)"
      metrics = [
        concat([local.alb_namespace, "HealthyHostCount"], local.target, [{ stat = "Minimum", label = "Healthy minimum", color = "#2ca02c" }]),
        concat([local.alb_namespace, "UnHealthyHostCount"], local.target, [{ stat = "Maximum", label = "Unhealthy maximum", color = "#d62728" }])
      ]
    },
    {
      title = "Target response time (seconds)"
      metrics = [for stat in ["Average", "p95"] :
        concat([local.alb_namespace, "TargetResponseTime"], local.target, [{ stat = stat, label = stat }])
      ]
    },
    {
      title = "Target responses per minute"
      metrics = [for code in ["2XX", "3XX", "4XX", "5XX"] :
        concat([local.alb_namespace, "HTTPCode_Target_${code}_Count"], local.target, [{ stat = "Sum", label = code }])
      ]
    },
    {
      title = "ALB-generated errors per minute"
      metrics = [for code in ["4XX", "5XX"] :
        concat([local.alb_namespace, "HTTPCode_ELB_${code}_Count"], local.alb, [{ stat = "Sum", label = code }])
      ]
    }
  ]

  database_metrics = [
    { title = "Database CPU (%)", metric = "CPUUtilization", stat = "Average" },
    { title = "Database connections", metric = "DatabaseConnections", stat = "Average" },
    { title = "Free storage (bytes)", metric = "FreeStorageSpace", stat = "Minimum" },
    { title = "Freeable memory (bytes)", metric = "FreeableMemory", stat = "Minimum" }
  ]

  # Never display raw messages or email content. The IDs join these tables to API responses.
  investigations = [
    {
      title  = "Recent application errors"
      filter = "status >= 500 or level = 'ERROR'"
    },
    {
      title  = "Recent API requests and scans"
      filter = "ispresent(request_id) and route like /^\\/api\\//"
    }
  ]
}

resource "aws_cloudwatch_dashboard" "operations" {
  dashboard_name = "${local.name}-operations"
  dashboard_body = jsonencode({
    start          = "-PT3H"
    periodOverride = "inherit"
    widgets = concat(
      [{
        type = "alarm", x = 0, y = 0, width = 24, height = 2
        properties = {
          title  = "PhishTrace • Alarm status"
          sortBy = "stateUpdatedTimestamp"
          alarms = concat(
            [for alarm in aws_cloudwatch_metric_alarm.threshold : alarm.arn],
            [aws_cloudwatch_metric_alarm.error_rate.arn]
          )
        }
      }],
      [for row, title in local.sections : {
        type       = "text", x = 0, y = tonumber(row), width = 24, height = 2
        properties = { markdown = "## ${title}", background = "transparent" }
      }],
      [for i, host in local.hosts : {
        type = "explorer", x = (i % 2) * 12, y = 4 + floor(i / 2) * 11, width = 12, height = 11
        properties = {
          region = local.region
          title  = host.title
          period = host.period
          metrics = [for metric in host.metrics : {
            resourceType = "AWS::EC2::Instance", metricName = metric, stat = host.stat
          }]
          labels = [
            { key = "Project", value = "phishtrace" },
            { key = "Environment", value = "demo" },
            { key = "Stack", value = "application" },
            { key = "State", value = "running" }
          ]
          # Explorer has its own grid inside the dashboard cell. Reserve only occupied slots.
          widgetOptions = {
            view          = "timeSeries"
            legend        = { position = "bottom" }
            widgetsPerRow = length(host.metrics)
            rowsPerPage   = 1
          }
        }
      }],
      [for i, graph in local.traffic : {
        type  = "metric", x = i < 3 ? i * 8 : (i - 3) * 12, y = i < 3 ? 28 : 34
        width = i < 3 ? 8 : 12, height = 6
        properties = {
          title  = graph.title, region = local.region, view = "timeSeries"
          period = 60, metrics = graph.metrics, yAxis = { left = { min = 0 } }
        }
      }],
      [for i, graph in local.database_metrics : {
        type = "metric", x = i * 6, y = 42, width = 6, height = 6
        properties = {
          title   = graph.title, region = local.region, view = "timeSeries"
          period  = 60, stat = graph.stat, yAxis = { left = { min = 0 } }
          metrics = [["AWS/RDS", graph.metric, "DBInstanceIdentifier", local.db_dimensions.DBInstanceIdentifier]]
        }
      }],
      [for i, query in local.investigations : {
        type = "log", x = 0, y = 50 + i * 6, width = 24, height = 6
        properties = {
          region = local.region, title = query.title, view = "table"
          query  = <<-QUERY
            SOURCE '${aws_cloudwatch_log_group.app.name}'
            | fields @timestamp, @logStream, status, method, route, duration_ms, event, request_id, scan_id
            | filter ${query.filter}
            | sort @timestamp desc
            | limit 30
          QUERY
        }
      }],
      [for cache in aws_elasticache_replication_group.stats : {
        type       = "text", x = 0, y = 62, width = 24, height = 2
        properties = { markdown = "## Valkey • shared statistics", background = "transparent" }
      }],
      [for cache in aws_elasticache_replication_group.stats : {
        type = "metric", x = 0, y = 64, width = 12, height = 6
        properties = {
          title = "Cache hits and misses per minute", region = local.region, period = 60, stat = "Sum"
          metrics = [for metric in ["CacheHits", "CacheMisses"] :
            ["AWS/ElastiCache", metric, "CacheClusterId", "${cache.replication_group_id}-001", "CacheNodeId", "0001"]
          ]
        }
      }],
      [for cache in aws_elasticache_replication_group.stats : {
        type = "metric", x = 12, y = 64, width = 12, height = 6
        properties = {
          title   = "Mean read command latency (µs)", region = local.region, period = 60, stat = "Average"
          metrics = [["AWS/ElastiCache", "GetTypeCmdsLatency", "CacheClusterId", "${cache.replication_group_id}-001", "CacheNodeId", "0001"]]
        }
      }]
    )
  })
}
