# IncidentIQ private academic demo

This snapshot runs one Next.js dashboard with a FastAPI backend and a monitoring scheduler. Only the dashboard listens publicly. A separate Neon database stores accounts, projects, observations and incidents. This demo starts empty.

## Sign in

Open the service URL in [Render](https://dashboard.render.com/). Use **demo** as the username. The password is the value of **DEMO_PASSWORD** in the service’s **Environment** tab. Keep it private. The app creates the account once and checks the original password when it restarts. Changing only this setting will prevent startup. Signups are closed.

## Recreate the demo if needed

1. Use a private GitHub repository with these files at its root. Give Render access only to that repository.
2. Create a dedicated [Neon Free](https://neon.com/pricing) PostgreSQL database in Singapore. In Connect, turn pooling off. Keep the connection string private.
3. In Render, choose New → Blueprint and select that repository. The included render.yaml specifies one Free web service. Enter the direct database connection string as NEON_DATABASE_URL in Render. The blueprint generates the other three secret values. If this is a replacement for an existing deployment, preserve the original secrets instead.
4. Verify the free plan before deploying. Stop if a card or payment is required. Do not deploy twice. When using the Render API directly, set the same environment variables yourself with fresh random values of 32–64 characters for the three secrets.
5. Open the service, sign in and add one public HTTPS service. Start with a five-minute interval. Check for a new observation while the app is awake. Use test data only.

## Limits

[Render Free](https://render.com/docs/free) pauses after 15 minutes without inbound traffic. Opening the site starts it again. Monitoring stops during sleep. The first page can take a minute to load. The disk is temporary. Neither service needs a computer running at home.

There is no hosted model server, external email delivery or GitHub write access. Model-generated explanations and semantic search need additional infrastructure. Keep local source scanning and repair tests on the development computer. This setup is for an academic demo, not continuous production monitoring.

The development repository contains scripts/package_render.py for building the snapshot and scripts/check_render.py for checking a Docker image tagged incidentiq-render-check:local against a disposable database.
