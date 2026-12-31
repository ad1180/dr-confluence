# Weekly copy. Off until enable_weekly_job is true.
# Step Functions starts the export, waits while Confluence builds the zip,
# then Lambda downloads the zip and uploads the HTML files to S3.
# Lambda disk is 10 GB, so the zip itself must stay under that.

locals {
  lambda_zip = "${path.module}/lambda.zip"
}

resource "aws_secretsmanager_secret" "confluence" {
  count                   = var.enable_weekly_job ? 1 : 0
  name                    = "${var.project_name}/export"
  recovery_window_in_days = 0
  description             = "Confluence site, email, classic API token, and space key for the HTML export."
}

resource "aws_cloudwatch_log_group" "start" {
  count             = var.enable_weekly_job ? 1 : 0
  name              = "/aws/lambda/${var.project_name}-start"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "check" {
  count             = var.enable_weekly_job ? 1 : 0
  name              = "/aws/lambda/${var.project_name}-check"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "publish" {
  count             = var.enable_weekly_job ? 1 : 0
  name              = "/aws/lambda/${var.project_name}-publish"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "states" {
  count             = var.enable_weekly_job ? 1 : 0
  name              = "/aws/vendedlogs/states/${var.project_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "lambda" {
  count = var.enable_weekly_job ? 1 : 0
  name  = "${var.project_name}-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  count      = var.enable_weekly_job ? 1 : 0
  role       = aws_iam_role.lambda[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda_work" {
  count = var.enable_weekly_job ? 1 : 0
  name  = "${var.project_name}-lambda-work"
  role  = aws_iam_role.lambda[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = aws_secretsmanager_secret.confluence[0].arn
      },
      {
        Effect   = "Allow"
        Action   = "s3:ListBucket"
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

resource "aws_lambda_function" "start" {
  count            = var.enable_weekly_job ? 1 : 0
  function_name    = "${var.project_name}-start"
  role             = aws_iam_role.lambda[0].arn
  filename         = local.lambda_zip
  source_code_hash = filebase64sha256(local.lambda_zip)
  handler          = "lambda_handler.start"
  runtime          = "python3.12"
  timeout          = 60
  memory_size      = 256

  environment {
    variables = {
      SECRET_ARN = aws_secretsmanager_secret.confluence[0].arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.start]

  lifecycle {
    precondition {
      condition     = fileexists(local.lambda_zip)
      error_message = "Build the Lambda package first: py -3 build_lambda.py"
    }
  }
}

resource "aws_lambda_function" "check" {
  count            = var.enable_weekly_job ? 1 : 0
  function_name    = "${var.project_name}-check"
  role             = aws_iam_role.lambda[0].arn
  filename         = local.lambda_zip
  source_code_hash = filebase64sha256(local.lambda_zip)
  handler          = "lambda_handler.check"
  runtime          = "python3.12"
  timeout          = 60
  memory_size      = 256

  environment {
    variables = {
      SECRET_ARN = aws_secretsmanager_secret.confluence[0].arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.check]

  lifecycle {
    precondition {
      condition     = fileexists(local.lambda_zip)
      error_message = "Build the Lambda package first: py -3 build_lambda.py"
    }
  }
}

resource "aws_lambda_function" "publish" {
  count            = var.enable_weekly_job ? 1 : 0
  function_name    = "${var.project_name}-publish"
  role             = aws_iam_role.lambda[0].arn
  filename         = local.lambda_zip
  source_code_hash = filebase64sha256(local.lambda_zip)
  handler          = "lambda_handler.publish"
  runtime          = "python3.12"
  timeout          = 900
  memory_size      = 2048

  ephemeral_storage {
    size = 10240
  }

  environment {
    variables = {
      SECRET_ARN       = aws_secretsmanager_secret.confluence[0].arn
      S3_BUCKET        = aws_s3_bucket.site.bucket
      RETENTION_COPIES = tostring(var.retention_copies)
    }
  }

  depends_on = [aws_cloudwatch_log_group.publish]

  lifecycle {
    precondition {
      condition     = fileexists(local.lambda_zip)
      error_message = "Build the Lambda package first: py -3 build_lambda.py"
    }
  }
}

resource "aws_iam_role" "states" {
  count = var.enable_weekly_job ? 1 : 0
  name  = "${var.project_name}-states"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "states.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "states_invoke" {
  count = var.enable_weekly_job ? 1 : 0
  name  = "${var.project_name}-invoke"
  role  = aws_iam_role.states[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "lambda:InvokeFunction"
        Resource = [
          aws_lambda_function.start[0].arn,
          aws_lambda_function.check[0].arn,
          aws_lambda_function.publish[0].arn
        ]
      },
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogDelivery",
          "logs:GetLogDelivery",
          "logs:UpdateLogDelivery",
          "logs:DeleteLogDelivery",
          "logs:ListLogDeliveries",
          "logs:PutResourcePolicy",
          "logs:DescribeResourcePolicies",
          "logs:DescribeLogGroups"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_sfn_state_machine" "weekly" {
  count    = var.enable_weekly_job ? 1 : 0
  name     = "${var.project_name}-weekly"
  role_arn = aws_iam_role.states[0].arn
  type     = "STANDARD"

  definition = jsonencode({
    Comment        = "Weekly Confluence HTML copy"
    StartAt        = "StartExport"
    TimeoutSeconds = 7200
    States = {
      StartExport = {
        Type     = "Task"
        Resource = "arn:aws:states:::lambda:invoke"
        Parameters = {
          FunctionName = aws_lambda_function.start[0].arn
          Payload      = {}
        }
        ResultSelector = {
          "poll_url.$" = "$.Payload.poll_url"
        }
        ResultPath = "$.export"
        Next       = "WaitForExport"
        Retry = [{
          ErrorEquals     = ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"]
          IntervalSeconds = 5
          MaxAttempts     = 2
          BackoffRate     = 2
        }]
      }
      WaitForExport = {
        Type    = "Wait"
        Seconds = 15
        Next    = "CheckExport"
      }
      CheckExport = {
        Type     = "Task"
        Resource = "arn:aws:states:::lambda:invoke"
        Parameters = {
          FunctionName = aws_lambda_function.check[0].arn
          Payload = {
            "poll_url.$" = "$.export.poll_url"
          }
        }
        ResultSelector = {
          "complete.$"     = "$.Payload.complete"
          "download_url.$" = "$.Payload.download_url"
        }
        ResultPath = "$.status"
        Next       = "ExportReady"
        Retry = [{
          ErrorEquals     = ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"]
          IntervalSeconds = 5
          MaxAttempts     = 2
          BackoffRate     = 2
        }]
      }
      ExportReady = {
        Type = "Choice"
        Choices = [{
          Variable      = "$.status.complete"
          BooleanEquals = true
          Next          = "PublishExport"
        }]
        Default = "WaitForExport"
      }
      PublishExport = {
        Type     = "Task"
        Resource = "arn:aws:states:::lambda:invoke"
        Parameters = {
          FunctionName = aws_lambda_function.publish[0].arn
          Payload = {
            "download_url.$" = "$.status.download_url"
          }
        }
        End = true
        Retry = [{
          ErrorEquals     = ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"]
          IntervalSeconds = 10
          MaxAttempts     = 1
          BackoffRate     = 2
        }]
      }
    }
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.states[0].arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [aws_iam_role_policy.states_invoke]
}

resource "aws_iam_role" "events" {
  count = var.enable_weekly_job ? 1 : 0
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

resource "aws_iam_role_policy" "events_start" {
  count = var.enable_weekly_job ? 1 : 0
  name  = "${var.project_name}-start-weekly"
  role  = aws_iam_role.events[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "states:StartExecution"
      Resource = aws_sfn_state_machine.weekly[0].arn
    }]
  })
}

resource "aws_cloudwatch_event_rule" "weekly" {
  count               = var.enable_weekly_job ? 1 : 0
  name                = "${var.project_name}-weekly"
  description         = "Export the Confluence space HTML copy once a week"
  schedule_expression = var.schedule_expression
}

resource "aws_cloudwatch_event_target" "weekly" {
  count    = var.enable_weekly_job ? 1 : 0
  rule     = aws_cloudwatch_event_rule.weekly[0].name
  arn      = aws_sfn_state_machine.weekly[0].arn
  role_arn = aws_iam_role.events[0].arn
}

resource "aws_sns_topic" "export" {
  count = var.enable_weekly_job ? 1 : 0
  name  = "${var.project_name}-export"
}

resource "aws_sns_topic_subscription" "export_email" {
  count     = var.enable_weekly_job ? 1 : 0
  topic_arn = aws_sns_topic.export[0].arn
  protocol  = "email"
  endpoint  = var.notification_email

  lifecycle {
    precondition {
      condition     = can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", var.notification_email))
      error_message = "Set notification_email in terraform.tfvars before enabling the weekly job."
    }
  }
}

resource "aws_cloudwatch_event_rule" "export_result" {
  count       = var.enable_weekly_job ? 1 : 0
  name        = "${var.project_name}-export-result"
  description = "Email when the weekly Confluence export succeeds or fails"
  event_pattern = jsonencode({
    source      = ["aws.states"]
    detail-type = ["Step Functions Execution Status Change"]
    detail = {
      stateMachineArn = [aws_sfn_state_machine.weekly[0].arn]
      status          = ["SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED"]
    }
  })
}

resource "aws_sns_topic_policy" "export" {
  count = var.enable_weekly_job ? 1 : 0
  arn   = aws_sns_topic.export[0].arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowEventBridge"
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.export[0].arn
      Condition = {
        ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.export_result[0].arn }
      }
    }]
  })
}

resource "aws_cloudwatch_event_target" "export_email" {
  count = var.enable_weekly_job ? 1 : 0
  rule  = aws_cloudwatch_event_rule.export_result[0].name
  arn   = aws_sns_topic.export[0].arn

  input_transformer {
    input_paths = {
      status = "$.detail.status"
      name   = "$.detail.name"
      start  = "$.detail.startDate"
      stop   = "$.detail.stopDate"
    }
    input_template = "\"Confluence weekly copy: <status>. Execution <name>. Started <start>. Stopped <stop>. If the status is not SUCCEEDED, open Step Functions confluence-dr-weekly and the Lambda logs.\""
  }

  depends_on = [aws_sns_topic_policy.export]
}
