## GitHub runner setup guide

Xeon and XPU self-hosted runners \| Sweep conversion and REST API publishing

Scope: onboard an existing Ubuntu vLLM Recipes validation runner. The two key additions are PerfSpect and trusted Intel internal CA certificates. Run checks as the GitHub Actions service user.

# 1. Install prerequisites

sudo apt update  
sudo apt install -y curl wget jq gh python3 openssl ca-certificates unzip  
docker info \>/dev/null

Docker must already be installed and accessible to the runner user. GitHub API access must comply with the organization IP allow list.

# 2. Install PerfSpect

mkdir -p ~/tools  
cd ~/tools  
wget https://github.com/intel/PerfSpect/releases/latest/download/perfspect.tgz  
tar -xzf perfspect.tgz  
sudo ln -sfn "\$HOME/tools/perfspect/perfspect" /usr/local/bin/perfspect  
command -v perfspect  
perfspect --version

Confirm the extracted executable path before creating the symlink. Prefer a pinned, validated release for production.

REPORT_DIR=\$(mktemp -d /tmp/perfspect-test.XXXXXX)  
perfspect report --format json --output "\$REPORT_DIR"  
find "\$REPORT_DIR" -type f -name '\*.json'

Expected: exactly one valid PerfSpect JSON report. Reference: https://github.com/intel/PerfSpect/releases

# 3. Configure Intel SHA384 Root CA

Required if the runner does not already trust the internal Intel CA. Missing trust causes curl error 60. Obtain the certificate from an approved Intel PKI source; the URL below was identified in the original certificate chain.

cd ~/tools  
wget http://pki.intel.com/crt/IntelSHA384RootCA.crt  
file IntelSHA384RootCA.crt  
openssl x509 -inform DER -in IntelSHA384RootCA.crt \\  
-out IntelSHA384RootCA.pem  
openssl x509 -in IntelSHA384RootCA.pem \\  
-noout -subject -issuer -dates -fingerprint -sha256

If the certificate is already PEM, omit -inform DER. The observed root is self-issued, valid November 23, 2021 through November 22, 2041. Observed SHA256 fingerprint:

71:70:10:AF:2B:D6:CC:62:2E:31:0A:48:E8:BE:B0:1E:  
3F:E8:5B:42:05:DC:EF:16:09:25:CC:A5:08:44:6F:04

Independently verify the fingerprint with Intel IT/PKI before trusting the certificate. Matching the server-provided certificate alone is not sufficient.

curl --cacert ~/tools/IntelSHA384RootCA.pem \\  
-sS -o /dev/null https://aibenchmarkinghub.intel.com/  
sudo install -m 0644 ~/tools/IntelSHA384RootCA.pem \\  
/usr/local/share/ca-certificates/IntelSHA384RootCA.crt  
sudo update-ca-certificates  
curl -sS -o /dev/null \\  
-w 'HTTP: %{http_code}\nSSL: %{ssl_verify_result}\n' \\  
https://aibenchmarkinghub.intel.com/

Expected: SSL verification result 0. A HEAD request may return HTTP 405 because the homepage supports GET. Do not use curl -k or --insecure with API credentials.

# 4. Configure runner labels

| **Label**                  | **Xeon example**        | **XPU example**         |
|----------------------------|-------------------------|-------------------------|
| Runner / OS / architecture | self-hosted, linux, x64 | self-hosted, linux, x64 |
| Validation                 | recipe-validation       | recipe-validation       |
| Location                   | local (or aws)          | local                   |
| Hardware                   | xeon6                   | b70                     |
| Card configuration         | N/A                     | 4c                      |
| Unique label (example)     | xeon6-runner-01         | b70-4c-runner-01        |

Use the original benchmark runner for historical conversion. The workflow verifies runner name, hostname, CPU topology and XPU DRM inventory count. A shared label can dispatch to the wrong runner and fail verification.

# 5. Configure API credentials (once per repository)

Generate API credentials in your AIHub profile: https://aibenchmarkinghub.intel.com/

GitHub repository → Settings → Secrets and variables → Actions → New repository secret. Configure the repository that actually runs the workflow.

| **Secret name**  | **Value**        |
|------------------|------------------|
| AIHUB_ACCESS_KEY | AIHub access key |
| AIHUB_SECRET_KEY | AIHub secret key |

Never hardcode credentials in scripts or store them in artifacts. Rotate exposed credentials.

# 6. Run conversion and publishing

| **Platform** | **Workflow file**                |
|--------------|----------------------------------|
| Xeon         | convert-sweep-xeon6-to-aihub.yml |
| XPU          | convert-sweep-xpu-to-aihub.yml   |

Enter the historical sweep run number, attempt, unique original runner label and verified benchmark-time vLLM version if needed. First test with publishing disabled; then enable publishing for a result not already imported.

The workflow converts concurrency measurements, saves the ZIP artifact, optionally publishes via REST API, and records the import response and benchmark URL. Avoid blindly retrying an uncertain POST; check AIHub first.

# 7. Runner readiness verification script

Execute as the GitHub Actions runner user. This test does not upload results or require API credentials.

\#!/usr/bin/env bash  
set -euo pipefail  
hostname  
whoami  
for cmd in gh jq python3 curl docker perfspect openssl; do  
command -v "\$cmd" \|\| { echo "Missing: \$cmd"; exit 1; }  
done  
docker info \>/dev/null  
perfspect --version  
REPORT_DIR=\$(mktemp -d)  
trap 'rm -rf "\$REPORT_DIR"' EXIT  
perfspect report --format json --output "\$REPORT_DIR"  
mapfile -t reports \< \<(find "\$REPORT_DIR" -type f -name '\*.json')  
if \[\[ \${#reports\[@\]} -ne 1 \]\]; then  
echo "Expected exactly one PerfSpect JSON"  
exit 1  
fi  
python3 -m json.tool "\${reports\[0\]}" \>/dev/null  
curl --silent --show-error --connect-timeout 30 --max-time 60 \\  
--output /dev/null \\  
--write-out 'HTTP: %{http_code}\nSSL: %{ssl_verify_result}\n' \\  
https://aibenchmarkinghub.intel.com/  
echo "Runner readiness check passed"

# 8. Onboarding checklist

☐ Install packages and verify Docker access.

☐ Install PerfSpect and verify a single JSON report.

☐ Independently verify and install Intel root CA; test TLS.

☐ Configure unique runner label and repository API secrets.

☐ Test conversion without upload, then with upload.

☐ Verify imported benchmark and returned URL in AIHub.

Validation status: explicit CA connectivity was demonstrated on the Xeon 6 runner. The consolidated readiness script and XPU end-to-end publishing have not been independently tested. Suggested future repository additions: docs/AIHub_Runner_Setup.md, scripts/setup_aihub_runner.sh and scripts/check_aihub_runner.sh.
