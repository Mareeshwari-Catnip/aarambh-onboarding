
import os
import boto3
from dotenv import load_dotenv

# Load the backend .env file
load_dotenv()

AWS_REGION = os.getenv("AWS_REGION")
MODEL_ID = os.getenv("BEDROCK_MODEL_ID")

# Check configuration
if not AWS_REGION:
    raise ValueError("AWS_REGION is missing in .env")

if not MODEL_ID:
    raise ValueError("BEDROCK_MODEL_ID is missing in .env")

# Create Bedrock Runtime client
bedrock = boto3.client(
    "bedrock-runtime",
    region_name=AWS_REGION
)

def test_bedrock_connection():
    print("AWS Region:", AWS_REGION)
    print("Bedrock Model ID:", MODEL_ID)
    print("Bedrock client initialized successfully!")


# Test AWS credentials
def test_aws_credentials():
    sts = boto3.client("sts", region_name=AWS_REGION)
    identity = sts.get_caller_identity()

    print("AWS credentials are working!")
    print("AWS account:", identity["Account"])

def test_model_response():
    response = bedrock.converse(
        modelId=MODEL_ID,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "text": "Hello! Reply with one short sentence."
                    }
                ]
            }
        ],
        inferenceConfig={
            "maxTokens": 100,
            "temperature": 0
        }
    )

    answer = response["output"]["message"]["content"][0]["text"]

    print("Bedrock model response:")
    print(answer)
