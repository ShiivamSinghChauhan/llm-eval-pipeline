# pricing tiers

- doc id: HV-FIN-002
- platform: HelioVolt Cloud Platform v4.1
- currency: USD
- updated: 2026-01-15
- annual discount pct: 15
- trial days: 30

## tiers

| tier | price_per_month | max_devices | rate_limit_per_min | data_retention_months | support | features |
|---|---|---|---|---|---|---|
| Starter | 49 | 25 | 100 | 6 | Standard 24h response | dashboard, basic alerts |
| Professional | 199 | 250 | 600 | 13 | Premium 4h response | dashboard, demand-response API, webhooks, advanced replacement |
| Enterprise | 599 | 5000 | 2000 | 13 | Enterprise 1h 24/7, 99.9% uptime SLA | all Professional, SSO/SAML, EU shard, dedicated CSM |

## overage

- per 1000 device msgs usd: 0.12
- note: Enterprise overage $0.12 per 1000 device messages

## example org

- slug: acme-hq-042
- tier: Enterprise
- arr usd: 310000