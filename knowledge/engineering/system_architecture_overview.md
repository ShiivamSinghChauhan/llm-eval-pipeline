# **HelioVolt System Architecture Overview** 

Document ID: HV-ENG-001 | Version 4.1 | Updated Feb 12, 2026 | Owner: Daniel Okoro (CTO) 

Text in figure: LS-200 / EcoPulse [at 10,16] | MQTTevery 10-60s [at 10,19] | AWS loT Core [at 39,28] | ECS Fargate API [at 70,28] | us-east-1/eu-central-1 [at 41,31] | app.heliovoltfake [at 70,31] | VoltGrid X500 [at 9,41] | mqtt8883 TLS [at 9,44] | RDS Postgres 15.4 [at 40,61] | S3 hv-prod-* [at 69,61] | hv-prod-pg-01 [at 39,64] | 13-mo retention [at 70,64] | Fig 1: Devices -> loT Core -> Fargate -> RDS/S3. Secrets in hv-prod/*, Okta SSO, Datadog + Pagers. [at 52,88]

Fig 1: Devices -> loT Core -> Fargate -> RDS/S3. Secrets in hv-prod/, Okta SSO, Datadog +Pagers. 

Figure 1: End-to-end flow. Devices (EcoPulse, VoltGrid X500, LS-200) publish to MQTT broker mqtt.heliovolt.fake:8883 via TLS. AWS IoT Core routes to ECS Fargate API (app.heliovolt.fake US, app-eu.heliovolt.fake EU in eu-central-1, VPC vpc-eu-042). Hot data in RDS Postgres 15.4 instance hv-prod-pg-01, cold telemetry in S3 hv-prod-telemetry (13-month rolling, then aggregated). Secrets in AWS Secrets Manager hv-prod/*. Auth via Okta SSO (Okta Verify, no SMS). Observability: Datadog + PagerDuty + Slack #eng-alerts. SEV1 if down >5 min or error >5%. 

**Key Decisions:** EU data never leaves eu-central-1 (GDPR). Rate limits 600 req/min Professional, 2000 Enterprise. retains CloudWatch 90 days. Deploy freeze Fri 3pm-Mon 9am CT; rollback SLA 15 min via rollback.yml to prior version (e.g., v4.1.7). Status at status.heliovolt.fake. 

HV-ENG-001 System Architecture Overview | HelioVolt Energy Solutions Inc. | Synthetic RAG test data