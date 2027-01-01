resource "aws_lb" "internal" {
  name                       = local.name
  internal                   = true
  load_balancer_type         = "application"
  subnets                    = var.network.private_subnet_ids
  security_groups            = [var.network.alb_group_id]
  drop_invalid_header_fields = true
}

resource "aws_lb_target_group" "app" {
  name                 = local.name
  vpc_id               = var.network.vpc_id
  protocol             = "HTTP"
  port                 = 8000
  target_type          = "instance"
  deregistration_delay = 30

  # Route only to hosts that can query PostgreSQL. EC2 health independently
  # controls host replacement so a shared database outage cannot churn the fleet.
  health_check {
    path                = "/health/ready"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener" "app" {
  load_balancer_arn = aws_lb.internal.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}
