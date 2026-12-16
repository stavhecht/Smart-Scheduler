# IAM roles for a regular AWS account (replaces AWS Academy's pre-made LabRole).
# ARNs are built from names so the role doesn't depend on the Lambda it grants
# access to (the Lambda depends on the role).

locals {
  account_id        = data.aws_caller_identity.current.account_id
  lambda_arn        = "arn:aws:lambda:${var.aws_region}:${local.account_id}:function:smart_scheduler_api"
}

# --- Lambda execution role ---
resource "aws_iam_role" "lambda" {
  name = "smart_scheduler_lambda_role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# cognito-idp:GetUser (access-token auth) and sts:GetCallerIdentity need no IAM grant.
resource "aws_iam_role_policy" "lambda" {
  name = "smart_scheduler_lambda_access"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
          "dynamodb:Query", "dynamodb:Scan", "dynamodb:BatchWriteItem", "dynamodb:BatchGetItem",
        ]
        Resource = aws_dynamodb_table.smart_scheduler_table.arn
      },
      # Async self-invoke for off-critical-path AI scoring (_scheduling._dispatch_ai_async).
      { Effect = "Allow", Action = "lambda:InvokeFunction", Resource = local.lambda_arn },
    ]
  })
}
