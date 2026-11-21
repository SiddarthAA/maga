# Hackathon AWS account: what we have

Everything here was read from the live account on **2026-11-21** with the AWS CLI (commands are in [§11](#11-refreshing-this-doc)). Quotas can change, so re-check anything critical.

**TL;DR:** admin access in `us-west-2` and `us-east-1` only. Every Claude model is available with huge quotas. Speech-to-text, text-to-speech and speech-to-speech are all available. There are **no GPUs** and instances are capped at **4xlarge**. Lambda has **110** free concurrent runs, and Fargate has **140 vCPU**. The account is temporary and probably gets cleaned up after the event.

---

## 1. Account and access

| | |
|---|---|
| Account ID | `011918714180` |
| Who you are | `arn:aws:sts::011918714180:assumed-role/WSParticipantRole/Participant` (AWS Workshop Studio participant) |
| Policies on the role | `AdministratorAccess`, `ReadOnlyAccess`, `AmazonBedrockFullAccess`, plus two workshop policies: `ws-default-policy` and `iam_policy-0` |
| Effective power | **Full admin, minus the explicit denies in [§2](#2-hard-restrictions)** |
| Max session length | 12 hours (`MaxSessionDuration: 43200`). The pasted keys expire within that window; when they do, get fresh ones from the event dashboard |
| Above us | An Organizations service control policy (SCP) from the event's org (`777661014695`). We can't read it, so there may be extra denies we haven't hit yet |
| Budget | None visible (`describe-budgets` returned nothing). Spend caps are unknown, so don't leave big things running |

### Setting up a new machine

```bash
# 1. Install the AWS CLI (user-local, no sudo; verifies AWS's GPG signature)
curl -fsSL https://awscli.amazonaws.com/v2/install.sh | bash
export PATH="$HOME/.local/bin:$PATH"

# 2. Credentials: paste the export block from the event dashboard into your shell,
#    or persist it in the default profile:
aws configure set aws_access_key_id     <ASIA...>
aws configure set aws_secret_access_key <...>
aws configure set aws_session_token     <...>
aws configure set region us-west-2

# 3. Check
aws sts get-caller-identity

# 4. Optional: AWS skills + MCP server for Claude Code / Codex / OpenCode
aws configure agent-toolkit --yes --region us-east-1
```

Never commit keys. They live in `~/.aws/credentials` or in env vars, never in this repo.

---

## 2. Hard restrictions

These come from the explicit `Deny` statements in our IAM policies, plus the SCP. An explicit deny beats `AdministratorAccess`.

### Regions: only `us-west-2` and `us-east-1`
Every regional action in any other region is denied (verified: us-east-2, eu-west-1 and ap-south-1 return `AccessDenied ... explicit deny in ... ws-default-policy`).

**Exempt** (these work regardless of region): IAM, STS, **S3**, **CloudFront**, **Route 53**, **WAF**, **Lightsail**, Global Accelerator, Braket, QuickSight, Direct Connect, Directory Service, Cloud Map, `bedrock:Invoke*`, plus read-only bits of EC2, ECR, ACM, CloudFormation, KMS and SSM.

Because `bedrock:Invoke*` is exempt, **cross-region inference profiles (`us.*`, `global.*`) work** even when Bedrock routes the request outside our two regions.

### EC2 instance sizes
`ec2:RunInstances` is denied for these instance types: `*6xlarge`, `*8xlarge`, `*10xlarge`, `*12xlarge`, `*16xlarge`, `*18xlarge`, `*24xlarge`, `*metal`, `x1*`, `z1*` and `f1.4xlarge`. **Treat 4xlarge as the ceiling.**

### No reserved-capacity purchases
EC2 Reserved Instances, host reservations and scheduled instances, RDS reserved instances and DynamoDB reserved capacity are all denied.

### No Organizations access
`organizations:*` is denied, and so is reading some workshop-owned resources (blocked by the SCP).

---

## 3. Pre-existing resources (don't touch)

The workshop put these here. Deleting them could break the event tooling.

| Resource | Region | What it is |
|---|---|---|
| CloudFormation stack `code-editor` | us-west-2 | Workshop Studio **Code Editor** (VS Code in the browser) behind CloudFront. Includes EC2 `i-0680cc51515d0ace9` (`m8g.large`, "CodeEditor"), 4 helper Lambdas (`code-editor-*`), 4 IAM roles and 1 Elastic IP |
| Lambda `WSConcurrencyCurtailer-DO-NOT-USE` | both | Workshop guardrail. Presumably it holds the 290 reserved Lambda concurrency (see [§6](#6-serverless-and-compute-quotas)). Protected by the SCP |
| IAM roles `WSParticipantRole`, `WSOpsRole`, `WSSystemRole`, `WSReaperRole`, `WSRestrictedActionsRole`, `WSLambdaCurtailerRole`, `EEOrganizations` | global | Event plumbing. **`WSReaperRole` suggests resources get cleaned up when the event ends** |
| Default VPC `172.31.0.0/16` | both | `vpc-0c8ce2cae9267b566` (us-west-2), `vpc-0a139bb26b0ee44d1` (us-east-1) |

There are **no S3 buckets, DynamoDB tables, ECS clusters, ECR repos or EKS clusters yet**: a clean slate.

---

## 4. Bedrock models

Every model below is `ACTIVE` in both regions unless noted. Claude 5.x models are called through **inference profiles**, which means prefixing the ID: `us.` keeps requests in US regions, `global.` routes anywhere for the most capacity. Test call: `us.anthropic.claude-haiku-5-5` in us-west-2 answered "ok".

### 4.1 Claude (Anthropic)

| Model | Profile ID (use this) | Tokens/min (cross-region `us.`) | Tokens/min (`global.`) |
|---|---|---|---|
| **Opus 5.5** (smartest) | `us.anthropic.claude-opus-5-5` | **30M** | 30M |
| Opus 5 | `us.anthropic.claude-opus-5` | 30M | 30M |
| **Sonnet 5.5** (balanced) | `us.anthropic.claude-sonnet-5-5` | **6M** | 6M |
| Sonnet 5 | `us.anthropic.claude-sonnet-5` | 6M | 6M |
| **Haiku 5.5** (fast/cheap) | `us.anthropic.claude-haiku-5-5` | **10M** | 10M |
| Fable 5.2 | `us.anthropic.claude-fable-5-2` | 10M | 10M |
| Fable 5.1 | `us.anthropic.claude-fable-5-1` | 20M | 10M |
| Fable 5 | `us.anthropic.claude-fable-5` | 4M | 4M |
| Older (4.x / 3.x) | `us.anthropic.claude-opus-4-8`, `-opus-4-7`, `-opus-4-6-v1`, `-sonnet-4-6`, `-sonnet-4-5-20250929-v1:0`, `-haiku-4-5-20251001-v1:0`, … | | |

- Each model has its **own** budget; the numbers don't add up into one pool.
- No requests-per-minute or per-day quotas are listed for Claude 5.x, only tokens per minute.
- **Output tokens count about 5x against the per-minute quota** on newer Claude models, so Sonnet's 6M is roughly 1.2M output tokens/min. That's still far more than we'll use.
- **`max_tokens` is reserved against the quota when a request starts.** Set it to what you actually need.
- Inputs are text and images. There is no audio input; use the speech services below for that.

### 4.2 Speech and audio

| Model | ID | In → out | Quota |
|---|---|---|---|
| **Nova 2 Sonic** | `amazon.nova-2-sonic-v1:0` | speech → speech + text (live two-way stream) | **20 concurrent sessions** |
| **Nova 2.5 Sonic** | `amazon.nova-2-5-sonic` | speech + text → speech + text | Not listed separately |
| **Voxtral Small 24B** (Mistral) | `mistral.voxtral-small-24b-2507` | speech + text → text (transcribe or understand audio) | 10k req/min, 100M tokens/min |
| **Voxtral Mini 3B** (Mistral) | `mistral.voxtral-mini-3b-2507` | speech + text → text | 10k req/min, 100M tokens/min |
| Nova 2 multimodal embeddings | `amazon.nova-2-multimodal-embeddings-v1:0` (**us-east-1 only**) | text/image/audio/video → embedding | |
| TwelveLabs Marengo 3.0 | `twelvelabs.marengo-embed-3-0-v1:0` (us-east-1) | text/image/speech/video → embedding | |

Sonic's live two-way streaming needs an SDK that supports HTTP/2 bidirectional streams. Sonic and Voxtral are listed as active, but **we haven't sent real audio to either yet**.

Bedrock has **no standalone text-to-speech model**. Use Polly ([§5](#5-speech-services-outside-bedrock)).

### 4.3 Embeddings and rerank (for search / RAG)
- Titan Text Embeddings v2 `amazon.titan-embed-text-v2:0`, Titan multimodal `amazon.titan-embed-image-v1`
- Cohere Embed v4 `cohere.embed-v4:0` (text + image), Embed v3 English/multilingual
- Rerank: `cohere.rerank-v3-5:0`, `amazon.rerank-v1:0`

### 4.4 Image and video
- **Image editing only** (Stability AI): upscale (fast/conservative/creative), inpaint, outpaint, erase object, remove background, search-and-replace, search-and-recolor, sketch/structure control, style guide, style transfer. These need an input image; **no plain text-to-image model is listed**.
- Video generation: Luma `luma.ray-v2:0` (text → video, **us-west-2 only**)
- Video understanding: TwelveLabs Pegasus `twelvelabs.pegasus-1-5-v1:0`

### 4.5 Other LLMs on Bedrock (same account, same API)
- **Amazon:** Nova Premier / Pro / Lite / Micro, Nova 2 Lite
- **OpenAI:** GPT-5.4, 5.5, 5.6 (luna/sol/terra), GPT-6 / 6.1 / 6.2 (astra/luna/sol/terra), gpt-oss 20b/120b (+ safeguard)
- **xAI:** Grok 4.6, 4.7
- **Moonshot:** Kimi K2.5, K2 Thinking, K3, K3.1
- **Qwen:** Qwen3 32B / 235B / Next 80B / VL 235B / Coder 30B, 480B
- **DeepSeek:** V3, V3.2
- **Mistral:** Large 3 (675B), Large, Pixtral Large, Magistral Small, Ministral 3B/8B/14B, Devstral 2
- **Z.AI:** GLM 4.7, 4.7 Flash, 5, 5.3
- **Others:** Google Gemma 3 (4B/12B/27B), NVIDIA Nemotron (Nano 9B/12B/30B, Super 120B), MiniMax M2 / M2.1 / M2.5, Writer Palmyra Vision 7B

Full live list: `aws bedrock list-foundation-models --region us-west-2`.

### 4.6 Bedrock platform features
`bedrock:*`, `bedrock-agentcore:*` and `bedrock-mantle:*` are all allowed, which covers Knowledge Bases (RAG), Agents, Guardrails, Flows, batch inference and **AgentCore** (managed agent runtime, memory and gateway).

---

## 5. Speech services outside Bedrock

Both were tested from this account: Transcribe answered, and Polly synthesized a generative-voice mp3.

### Amazon Transcribe (speech-to-text)
| Quota (us-west-2) | Value |
|---|---|
| Concurrent live streams (HTTP/2 + WebSocket) | **25** |
| New live streams started per second | 25 |
| Concurrent batch (file) jobs | 250 |
| Concurrent call-analytics / medical streams | 25 each |
| Custom language models | 3 |

### Amazon Polly (text-to-speech)
| Quota (us-west-2) | Value |
|---|---|
| `SynthesizeSpeech`, generative voices | **8 requests/sec** |
| `SynthesizeSpeech`, standard voices | 80 requests/sec |
| Characters per `SynthesizeSpeech` request | **3,000** |
| Long-form async task (`StartSpeechSynthesisTask`) | 100,000 chars; 1 req/s generative, 10 req/s standard |
| Generative voices available | 55 |

### Other AI services allowed
Rekognition (images/video), Comprehend (NLP), Translate, Textract (OCR), Personalize, Forecast, Lex (chatbots), SageMaker (but with no GPU quota, see [§6](#6-serverless-and-compute-quotas)).

---

## 6. Serverless and compute quotas

Same in both regions unless noted.

### Lambda
| | |
|---|---|
| Account concurrency | 400 |
| **Unreserved (available to us)** | **110** (the other 290 are reserved, presumably by `WSConcurrencyCurtailer`) |
| Max run time | 15 min (fixed AWS limit) |
| Memory | up to 10 GB |
| Request/response body (synchronous) | 6 MB, so upload big audio to S3 via a presigned URL |
| Deploy package | 250 MB unzipped, or a container image up to 10 GB |

### Fargate (ECS / EKS serverless containers)
| | |
|---|---|
| On-demand vCPU | **140** |
| Spot vCPU | 140 |

### EC2 (vCPU quotas)
| Instance family | On-demand | Spot |
|---|---|---|
| Standard (A, C, D, H, I, M, R, T, Z) | **256** | 256 |
| **G and VT (GPU)** | **0** | 0 |
| **P (GPU)** | **0** | 0 |
| Inf (Inferentia) | 8 | 8 |
| Trn (Trainium) | 8 | 0 |
| DL | 96 | 96 |
| F (FPGA) | 64 | 64 |
| HPC | 192 | n/a |
| X, high memory | 0 | 0 |

Plus the **4xlarge size ceiling** from [§2](#2-hard-restrictions). One `m8g.large` (2 vCPU) is already used by the Code Editor in us-west-2.

### EKS
| | |
|---|---|
| Clusters per region | 100 |
| Managed node groups per cluster | 30 |
| Nodes per node group | 450 |

The real cap is the 256-vCPU EC2 quota (or 140 Fargate vCPU). The control plane costs about $0.10/hr.

### Networking
| | |
|---|---|
| VPCs per region | 5 (1 used: the default VPC) |
| Elastic IPs | 5 (us-west-2: 1 used by the Code Editor) |
| NAT gateways per availability zone | 5 |

---

## 7. What else is available

With `AdministratorAccess`, any AWS service works in our two regions. The most relevant for a hackathon:

- **Hosting:** S3 + CloudFront, Amplify Hosting, Lightsail containers (simplest container to an HTTPS URL), App Runner, Elastic Beanstalk
- **API:** API Gateway (HTTP / REST / WebSocket), AppSync (GraphQL), Lambda function URLs
- **Data:** DynamoDB, Aurora Serverless / DSQL, RDS, ElastiCache, OpenSearch (+ Serverless), S3 Vectors
- **Async:** SQS, SNS, EventBridge, Step Functions, Kinesis
- **Auth:** Cognito
- **Messaging users:** SES (email), End User Messaging (SMS, WhatsApp)
- **Infra as code / CI:** CDK, CloudFormation, CodeBuild, CodePipeline
- **Observability:** CloudWatch, X-Ray

---

## 8. Gotchas and design limits

1. **Our scaling ceilings are the speech services, not Claude:** 20 Sonic sessions, 25 Transcribe live streams, 8 Polly generative requests/sec.
2. **No GPUs.** Don't plan on self-hosting Whisper, open-source TTS or any model. Use the managed APIs.
3. **Lambda can't hold a live voice stream for long** (15 min max). Live voice needs Fargate (or EC2).
4. **Credentials expire** (12h max). Errors like `ExpiredToken` mean it's time to paste fresh ones.
5. **The account will probably be wiped** (`WSReaperRole`). Keep all code and infrastructure in this repo, as CDK, so we can redeploy anywhere.
6. **Don't delete the `code-editor` stack or anything named `WS*`.**
7. **Remember the 6 MB Lambda payload limit** for audio: use S3 presigned uploads.
8. Model output counts about 5x toward the per-minute quota, and `max_tokens` is reserved up front.

---

## 9. Tooling installed on the dev machine

- **AWS CLI v2.42.1** in `~/.local/bin` (credentials in the `default` profile, region `us-west-2`)
- **AWS Agent Toolkit**: 25 AWS skills in `~/.claude/skills` and `~/.agents/skills`, plus an `aws-mcp` MCP server registered for Claude Code (`~/.claude.json`), Codex and OpenCode. Skills auto-update through a hook. The MCP endpoint lives in us-east-1 regardless of our region.
- The repo's `CLAUDE.md` holds the AWS agent rules (between the `BEGIN/END AWS Agent Toolkit rules` markers).

## 10. AWS agent skills catalog

★ = installed locally. The other 105 are fetched on demand by the `aws-mcp` server. Search with `aws agent-toolkit search-skills --search-query <text>`.

- **AI/ML:** ★amazon-bedrock, ★aws-ai-ml, ★ocr-document-processing-skill, storing-and-querying-vectors, caching-for-llm-inference, amazon-workspaces-agent-access, aws-marketplace-agentic-commerce, amazon-braket
- **Hosting:** ★launch-with-aws, aws-amplify, aws-blocks, deploying-containers-to-amazon-lightsail, ★aws-containers, ★aws-compute, launching-ec2-instance-with-best-practices, setting-up-ec2-instance-profiles, amazon-ec2-image-builder
- **Serverless:** ★aws-serverless, aws-lambda-web-functions, aws-lambda-durable-functions, aws-lambda-microvms, aws-lambda-managed-instances, aws-step-functions, amazon-eventbridge-event-bus, connecting-lambda-to-api-gateway, connecting-lambda-to-dynamodb, creating-api-gateway-stage, deploying-custom-domain-rest-api, processing-s3-uploads-with-step-functions, debugging-lambda-timeouts, enabling-lambda-vpc-internet-access
- **Databases:** ★aws-database, amazon-dynamodb, aurora-dsql, amazon-aurora-postgresql, amazon-aurora-mysql, creating-amazon-aurora-db-cluster-with-instances, rds-oss, rds-oracle, rds-sqlserver, rds-db2, amazon-elasticache, amazon-documentdb, amazon-neptune, amazon-opensearch-service, amazon-keyspaces, timestream-influxdb, dms-schema-conversion, exporting-rds-to-s3
- **Storage:** ★aws-storage, securing-s3-buckets, querying-aws-s3, troubleshooting-efs, troubleshooting-s3-files
- **Messaging/streaming:** ★aws-messaging-and-streaming, amazon-ses, aws-sms-voice, aws-social-messaging, managing-amazon-kinesis-data-streams, managing-amazon-msk, migrate-to-msk, developing-applications-on-managed-service-for-apache-flink
- **Data/analytics:** querying-data-lake, ingesting-into-data-lake, creating-data-lake-table, finding-data-lake-assets, exploring-data-catalog, managing-data-catalog, managing-data-asset-access, connecting-to-data-source, managing-glue-jobs, troubleshoot-spark-job, migrating-hive-tables-to-s3-tables, redshift-guide, migrating-to-amazon-redshift, querying-aws-athena, querying-aws-cloudwatch, querying-aws-redshift, querying-aws-sagemaker-catalog, authoring-mwaa-workflow, debugging-mwaa-workflow, testing-mwaa-workflow, upgrading-mwaa-environments, aws-cleanrooms
- **Security:** ★aws-auth, ★aws-iam, ★aws-security, ★signing-in-to-aws, creating-secrets-using-best-practices, setting-up-cloudtrail-multi-region, waf, shieldadvanced
- **Networking:** ★aws-networking, route53, cloudfront, creating-production-vpc-multi-az, configuring-vpc-endpoints-for-private-aws-service-access, connecting-vpcs-with-peering, transitgateway, directconnect, sitetositevpn, aws-network-monitoring
- **Infra as code / CI / dev tools:** ★aws-cdk, ★aws-cloudformation, ★aws-deployment, aws-emulator (local AWS API emulator), aws-transform, ★aws-sdk-python-usage, ★aws-sdk-js-v3-usage, ★aws-sdk-swift-usage
- **Observability:** ★aws-observability, ★aws-investigation, setting-up-cloudwatch-observability, setting-up-cloudwatch-alarm-notifications, troubleshooting-application-failures, troubleshooting-aws-device-farm-runs
- **Resilience:** aws-resilience-lifecycle, resilience-hub-getting-started, resilience-hub-failure-mode-assessment, resilience-hub-multi-account, resilience-program-design, aws-fault-injection-service, recovery-controller-setup, arc-region-switch
- **Cost/business:** ★aws-billing-and-cost-management, ★aws-well-architected-review, aws-marketplace-metering, finding-aws-customer-stories
- **Other:** aws-media-services, setting-up-workspaces-applications

---

## 11. Refreshing this doc

```bash
aws sts get-caller-identity
aws iam list-attached-role-policies --role-name WSParticipantRole
aws bedrock list-foundation-models --region us-west-2 --query 'modelSummaries[].modelId'
aws bedrock list-inference-profiles --region us-west-2 --query 'inferenceProfileSummaries[].inferenceProfileId'
aws service-quotas list-service-quotas --service-code bedrock    --region us-west-2   # also: transcribe, polly, ec2, eks, fargate, vpc
aws lambda get-account-settings --region us-west-2
aws cloudformation list-stacks --region us-west-2 --stack-status-filter CREATE_COMPLETE
```
