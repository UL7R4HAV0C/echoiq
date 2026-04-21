# Architecture

_Fill this in during hour 2-3, right after picking the problem and before splitting work._

## Flow diagram

```
User
  ↓
[Frontend: Next.js on S3 + CloudFront]
  ↓   HTTPS
[Backend: FastAPI on AWS App Runner]
  ↓              ↓                 ↓
[Bedrock:    [S3: file        [DynamoDB:
 Claude 3.5   storage]         structured
 Sonnet]                       data]
```

Replace/extend with problem-specific components.

## Components

### Frontend
- Pages: `/`, ...
- Key components: ...
- State management: React Query + local state

### Backend
- Endpoints: see `api-contract.md`
- External services: Bedrock, S3, DynamoDB
- Key business logic: ...

### Data
- What's stored: ...
- Where (S3 / DynamoDB / RDS): ...
- Schema: ...

## Out-of-scope (consciously skipping)
- Auth
- Multi-tenancy
- Rate limiting
- Background jobs / queues

## Trade-offs we're aware of
<!-- One-line explanations of decisions a judge or reviewer might ask about -->
- Chose App Runner over Lambda because: ...
- Chose DynamoDB over RDS because: ...
