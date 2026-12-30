# Switching on the assistant (Amazon Bedrock)

For the AWS administrator. The application stays on our own server. Only the assistant's model calls go to Amazon Bedrock,
and each call carries the question plus a small summary of the figures a tool returned (chains, states, categories), never the
dataset or single rows.

Status: built and tested with a stand-in for Bedrock. **Not yet tried against a real AWS account**, so confirm the IAM
policy and the model id below in the console before relying on them.

## What is needed

1. Bedrock access in an India region (ap-south-1 Mumbai or ap-south-2 Hyderabad).
2. Model access for an Anthropic Claude model (a Sonnet-class model to start). Use the India inference profile so requests
   stay inside India; its id starts with `in.` (copy the exact id from the Bedrock console).
3. A guardrail (recommended, see below).
4. An IAM identity for the app, limited to that model and guardrail.
5. Outbound HTTPS from the server to the Bedrock endpoint of the region (firewall or proxy).
6. CloudTrail on, and a monthly budget with alerts for the account.

## Settings (`.env` on the server)

| Setting | Meaning |
| --- | --- |
| `BEDROCK_MODEL_ID` | The model or inference profile id. The assistant is off until this is set. |
| `BEDROCK_REGION` | Default `ap-south-1`. |
| `BEDROCK_GUARDRAIL_ID`, `BEDROCK_GUARDRAIL_VERSION` | The guardrail attached to every call. Use `DRAFT` while testing, a numbered version in use. |
| `BEDROCK_MAX_TOKENS` | Longest reply, default 1200. |
| `ASSISTANT_DAILY_LIMIT` | Questions per person per day, default 100. |

AWS credentials do not go in `.env`. The AWS library finds them in the usual places. Preferred on an on-premise server: IAM
Roles Anywhere (short-lived credentials). Otherwise the standard `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` environment
variables or an AWS profile for a dedicated IAM user, kept out of the repository and rotated.

Install the AWS library on the server: `pip install -r requirements.txt` (it adds `boto3`).

## IAM policy (a template: check the resource ARNs in the console)

The app needs to call the model and use the guardrail, nothing else:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow",
     "Action": ["bedrock:InvokeModel"],
     "Resource": ["<arn of the inference profile>", "<arn of the underlying foundation model in each region the profile routes to>"]},
    {"Effect": "Allow",
     "Action": ["bedrock:ApplyGuardrail"],
     "Resource": ["<arn of the guardrail>"]}
  ]
}
```

The Converse API is authorised through `bedrock:InvokeModel`. An inference profile also needs access to the model in the regions
it routes to. If a call is refused, the person sees "The assistant is not allowed to use AWS right now"; the IAM policy
simulator and CloudTrail show which permission is missing.

## Guardrail (suggested settings)

- Content filters on, with prompt-attack detection (Standard tier).
- Denied topics: anything outside promo, margin and P&L (for example legal or investment advice).
- Sensitive information: mask personal details (phone numbers, email addresses).
- Contextual grounding check: tune it with sample questions (it compares an answer with the source it was given).
- A blocked-message text such as "I can only help with promo, margin and P&L questions in this tool."

When a guardrail blocks a question, the person sees that message and the app marks the answer as blocked.

## Data and logging decisions (for IT and security)

- Each question sends the question text and the figures the tools return for it. Confirm that aggregated figures may go to AWS
  before real data is used. Until then run the assistant on the sample data only.
- Do not switch on Bedrock model invocation logging unless security agrees: it would store prompts and answers, which contain
  figures. CloudTrail records that calls were made, not their content, and is enough for an audit trail.
- The app itself stores no questions or answers. It keeps only a count of questions and tokens per person per day (for the
  daily limit) and notes in the activity log that the assistant was used.

## Checking it works

1. Set the settings, restart the app, sign in and open **Assistant** in the menu (it appears once a model is set).
2. Ask "Which chains have the lowest contribution percentage?" The answer should match the P&L screen.
3. Ask for a scenario ("what if we cut promo by one point on the weakest chain"). A button should appear that opens it in the
   simulator, with the same numbers.
4. Sign in as a key-account manager and check they only get their own chains and nothing below contribution.
5. Try a question outside the tool's scope and an attempt to override its rules; the guardrail should refuse.
