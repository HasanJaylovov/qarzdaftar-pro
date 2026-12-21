# QarzFy V25 Web

React + TypeScript + Vite starter dashboard for the QarzFy V25 API.

## Run locally

```bash
cd web
npm install
cp .env.example .env
npm run dev
```

The API defaults to `http://localhost:8000/api/v1`. Set `VITE_API_BASE_URL` to the staging API URL when available.

## Build check

\`\`\`bash
npm run build
\`\`\`

## Current scope

- Phone/password login and owner registration.
- Store selection when a user belongs to multiple stores.
- Client list and client creation.
- Debt/payment totals and cash summary cards.
- Cash inflow/outflow entry form.
- Debt creation for owner/manager and payment acceptance for owner/manager/cashier.
- Role-aware dashboard cards and operation forms.
- Access token is held in sessionStorage for the browser tab. This starter does not yet have refresh-token rotation; production authentication hardening is required before launch.

This web app is a staging starter only. It is not deployed and does not modify the Android application or production services.
