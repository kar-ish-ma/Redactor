# Deploying to Azure Container Apps

The image is built by CI and pushed to `ghcr.io/kar-ish-ma/redactor`. Make the package public first: GitHub > your profile > Packages > redactor > Package settings > Change visibility > Public.

## Steps

1. Install the Azure CLI and sign in: `az login`.
2. Register providers once:
   `az provider register -n Microsoft.App --wait` and `az provider register -n Microsoft.OperationalInsights --wait`.
3. Create a resource group:
   `az group create -n redactor-rg -l westeurope`
4. Create the environment:
   `az containerapp env create -n redactor-env -g redactor-rg -l westeurope`
5. Create the app from the public image, scaling to zero:
   ```
   az containerapp create -n redactor -g redactor-rg --environment redactor-env \
     --image ghcr.io/kar-ish-ma/redactor:latest \
     --target-port 8000 --ingress external \
     --min-replicas 0 --max-replicas 1 \
     --cpu 1.0 --memory 2.0Gi \
     --env-vars REDACTOR_OUTPUT_DIR=/tmp/redactor-out REDACTOR_OUTPUT_TTL=900 TESSERACT_CMD=/usr/bin/tesseract
   ```
   Use a SHA tag instead of `latest` to pin a version.
6. Get the URL: `az containerapp show -n redactor -g redactor-rg --query properties.configuration.ingress.fqdn -o tsv`. The first request after idle is slow (cold start).
7. **Budget alert (do this before sharing the URL).** Portal > Cost Management > Budgets > Add: scope = `redactor-rg`, amount e.g. 5 USD/month, alert at 50% and 90% (actual) sent to your email.
8. Update after a new push: `az containerapp update -n redactor -g redactor-rg --image ghcr.io/kar-ish-ma/redactor:<sha>`.
9. Tear down when finished: `az group delete -n redactor-rg`.

## Environment variables

| Variable | Meaning |
|---|---|
| `REDACTOR_DEBUG` | `1` enables Flask debug in `python app.py`. Leave unset in production (gunicorn ignores it). |
| `REDACTOR_OUTPUT_DIR` | Where redacted files are written temporarily. Default: inside the app folder. Use a writable path such as `/tmp/redactor-out`. |
| `REDACTOR_OUTPUT_TTL` | Seconds before outputs are deleted. Default 900. |
| `REDACTOR_AUDIT_LOG` | File path for the JSON audit log. Default: stderr (visible in Container Apps logs). Metadata only. |
| `TESSERACT_CMD` | Path to the tesseract binary. In the image: `/usr/bin/tesseract`. |

Note: with more than one replica, output files are per-replica, so keep `--max-replicas 1`.
