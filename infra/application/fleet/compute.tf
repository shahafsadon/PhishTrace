resource "aws_launch_template" "app" {
  name_prefix   = "${local.name}-"
  image_id      = var.ami
  instance_type = "t3.small"

  iam_instance_profile {
    name = aws_iam_instance_profile.app.name
  }
  network_interfaces {
    device_index                = 0
    associate_public_ip_address = true
    delete_on_termination       = true
    security_groups             = [var.network.application_group_id]
  }
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }
  credit_specification {
    cpu_credits = "standard"
  }
  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      encrypted             = true
      volume_size           = 8
      volume_type           = "gp3"
      delete_on_termination = true
    }
  }
  tag_specifications {
    resource_type = "volume"
    tags          = { Name = local.name, Project = "phishtrace", Environment = "demo", ManagedBy = "terraform" }
  }
  user_data = base64encode(templatefile("${path.module}/bootstrap.sh.tftpl", {
    image     = var.image
    database  = var.database
    log_group = aws_cloudwatch_log_group.app.name
    cache = local.use_cache ? {
      host       = aws_elasticache_replication_group.stats[0].primary_endpoint_address
      user       = aws_elasticache_user.stats[0].user_name
      secret_arn = aws_secretsmanager_secret.cache[0].arn
    } : null
  }))
}

resource "aws_autoscaling_group" "app" {
  name                = local.name
  min_size            = 2
  desired_capacity    = 2
  max_size            = 2
  vpc_zone_identifier = var.network.public_subnet_ids
  target_group_arns   = [aws_lb_target_group.app.arn]

  # SSM must be usable before the schema exists. Never replace both hosts on DB failure.
  health_check_type         = "EC2"
  wait_for_capacity_timeout = "10m"
  availability_zone_distribution {
    capacity_distribution_strategy = "balanced-only"
  }
  launch_template {
    id      = aws_launch_template.app.id
    version = aws_launch_template.app.latest_version
  }
  # Deliberately omit instance_refresh. A launch template update sets the version
  # for new hosts. Gate each replacement on ALB readiness and cache evidence
  # using the deployment runbook, since EC2 health alone cannot verify either.
  dynamic "tag" {
    for_each = { Name = local.name, Project = "phishtrace", Environment = "demo", ManagedBy = "terraform", Stack = "application" }
    content {
      key                 = tag.key
      value               = tag.value
      propagate_at_launch = true
    }
  }
  depends_on = [aws_lb_listener.app, aws_iam_role_policy.app]
}
