# The daily job is off until enable_daily_job is true.
# A few GB will not reliably finish inside Lambda's 15 minute limit, so this
# uses Fargate in the account's default VPC. A public IP lets the task reach
# Confluence and AWS APIs without a NAT gateway.

data "aws_vpc" "default" {
  count   = var.enable_daily_job ? 1 : 0
  default = true
}

data "aws_subnets" "default" {
  count = var.enable_daily_job ? 1 : 0
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default[0].id]
  }
}

resource "aws_ecr_repository" "export" {
  count                = var.enable_daily_job ? 1 : 0
  name                 = var.project_name
  image_tag_mutability = "MUTABLE"
  force_delete         = true
}

resource "aws_ecs_cluster" "export" {
  count = var.enable_daily_job ? 1 : 0
  name  = var.project_name
}

resource "aws_cloudwatch_log_group" "export" {
  count             = var.enable_daily_job ? 1 : 0
  name              = "/ecs/${var.project_name}"
  retention_in_days = 14
}

resource "aws_secretsmanager_secret" "confluence" {
  count                   = var.enable_daily_job ? 1 : 0
  name                    = "${var.project_name}/export"
  recovery_window_in_days = 0
  description             = "Confluence site, email, classic API token, and space key for the HTML export."
}

resource "aws_iam_role" "task_execution" {
  count = var.enable_daily_job ? 1 : 0
  name  = "${var.project_name}-execution"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "task_execution" {
  count      = var.enable_daily_job ? 1 : 0
  role       = aws_iam_role.task_execution[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "read_secret" {
  count = var.enable_daily_job ? 1 : 0
  name  = "${var.project_name}-read-secret"
  role  = aws_iam_role.task_execution[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "secretsmanager:GetSecretValue"
      Resource = aws_secretsmanager_secret.confluence[0].arn
    }]
  })
}

resource "aws_iam_role" "task" {
  count = var.enable_daily_job ? 1 : 0
  name  = "${var.project_name}-task"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "write_site" {
  count = var.enable_daily_job ? 1 : 0
  name  = "${var.project_name}-write-site"
  role  = aws_iam_role.task[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.site.arn
      },
      {
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:PutObject",
          "s3:DeleteObject",
          "s3:AbortMultipartUpload"
        ]
        Resource = "${aws_s3_bucket.site.arn}/*"
      }
    ]
  })
}

resource "aws_security_group" "task" {
  count       = var.enable_daily_job ? 1 : 0
  name        = "${var.project_name}-export"
  description = "Outbound HTTPS for the Confluence export task"
  vpc_id      = data.aws_vpc.default[0].id

  egress {
    description      = "HTTPS to Confluence, S3, ECR, and CloudWatch"
    from_port        = 443
    to_port          = 443
    protocol         = "tcp"
    cidr_blocks      = ["0.0.0.0/0"]
    ipv6_cidr_blocks = ["::/0"]
  }
}

resource "aws_ecs_task_definition" "export" {
  count                    = var.enable_daily_job ? 1 : 0
  family                   = var.project_name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "1024"
  memory                   = "2048"
  execution_role_arn       = aws_iam_role.task_execution[0].arn
  task_role_arn            = aws_iam_role.task[0].arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  ephemeral_storage {
    size_in_gib = 40
  }

  container_definitions = jsonencode([
    {
      name      = "export"
      image     = "${aws_ecr_repository.export[0].repository_url}:latest"
      essential = true
      environment = [
        { name = "S3_BUCKET", value = aws_s3_bucket.site.bucket },
        { name = "AWS_REGION", value = var.aws_region },
        { name = "AWS_DEFAULT_REGION", value = var.aws_region },
        { name = "RETENTION_DAYS", value = tostring(var.retention_days) }
      ]
      secrets = [
        { name = "CONFLUENCE_BASE_URL", valueFrom = "${aws_secretsmanager_secret.confluence[0].arn}:confluence_base_url::" },
        { name = "CONFLUENCE_EMAIL", valueFrom = "${aws_secretsmanager_secret.confluence[0].arn}:confluence_email::" },
        { name = "CONFLUENCE_API_TOKEN", valueFrom = "${aws_secretsmanager_secret.confluence[0].arn}:confluence_api_token::" },
        { name = "CONFLUENCE_SPACE_KEY", valueFrom = "${aws_secretsmanager_secret.confluence[0].arn}:space_key::" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.export[0].name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "export"
        }
      }
    }
  ])
}

resource "aws_iam_role" "events" {
  count = var.enable_daily_job ? 1 : 0
  name  = "${var.project_name}-schedule"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "events_run" {
  count = var.enable_daily_job ? 1 : 0
  name  = "${var.project_name}-run-task"
  role  = aws_iam_role.events[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ecs:RunTask"
        Resource = aws_ecs_task_definition.export[0].arn
        Condition = {
          ArnEquals = { "ecs:cluster" = aws_ecs_cluster.export[0].arn }
        }
      },
      {
        Effect = "Allow"
        Action = "iam:PassRole"
        Resource = [
          aws_iam_role.task_execution[0].arn,
          aws_iam_role.task[0].arn
        ]
      }
    ]
  })
}

resource "aws_cloudwatch_event_rule" "daily" {
  count               = var.enable_daily_job ? 1 : 0
  name                = "${var.project_name}-daily"
  description         = "Export the Confluence space HTML copy"
  schedule_expression = var.schedule_expression
}

resource "aws_cloudwatch_event_target" "daily" {
  count    = var.enable_daily_job ? 1 : 0
  rule     = aws_cloudwatch_event_rule.daily[0].name
  arn      = aws_ecs_cluster.export[0].arn
  role_arn = aws_iam_role.events[0].arn

  ecs_target {
    task_definition_arn = aws_ecs_task_definition.export[0].arn
    task_count          = 1
    launch_type         = "FARGATE"
    platform_version    = "LATEST"

    network_configuration {
      subnets          = data.aws_subnets.default[0].ids
      security_groups  = [aws_security_group.task[0].id]
      assign_public_ip = true
    }
  }
}

resource "local_file" "run_task" {
  count    = var.enable_daily_job ? 1 : 0
  filename = "${path.module}/run-task.generated.json"
  content = jsonencode({
    cluster        = aws_ecs_cluster.export[0].name
    launchType     = "FARGATE"
    taskDefinition = aws_ecs_task_definition.export[0].family
    networkConfiguration = {
      awsvpcConfiguration = {
        subnets        = data.aws_subnets.default[0].ids
        securityGroups = [aws_security_group.task[0].id]
        assignPublicIp = "ENABLED"
      }
    }
  })
}
