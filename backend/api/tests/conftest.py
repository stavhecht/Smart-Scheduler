import os

# boto3 clients need a region at import time; Lambda sets one, tests may not.
os.environ.setdefault("AWS_DEFAULT_REGION", "eu-north-1")
