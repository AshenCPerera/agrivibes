# AgriVibe on Azure: step-by-step deployment checklist

Follow the parts in order. Tick each box as you go.
`<VM-IP>` means your server's public IP address (you get it in Part B).

**What you are building:** one free Azure Linux server (the Azure version of an AWS EC2 instance)
that runs AgriVibe with Docker Compose. GitHub has already built the four app images and stored
them on GHCR, so the server only downloads and runs them.

```
Internet ──► port 7860 ──► frontend ──► backend ──► FieldSat (satellite + weather)
                                              └──► market (made-up prices, Case 1)
Only port 7860 is open. Everything else stays private inside the server.
```

---

## Part A · Prepare (on your PC and websites) · about 15 minutes

- [ ] **A1. Ask your instructors** that an Azure virtual machine is accepted instead of AWS EC2
      (the spec says "EC2 or an equivalent virtual server"). Keep their reply.
- [ ] **A2. Check the images are built.** Open https://github.com/AshenCPerera/agrivibes/actions
      → the latest **Publish images** run has a green tick.
- [ ] **A3. Get your Langfuse keys.** cloud.langfuse.com → your project → **Settings** →
      **API Keys** → **Create new API keys**. Copy the public key (`pk-lf-…`) and secret key (`sk-lf-…`).
- [ ] **A4. Make your server `.env` file on your PC.** In your project folder
      `C:\Platfrom One\Final Projcet SLIM\agrivibes`, open the root `.env` in Notepad and make
      sure it has all of these lines, with your real values after the `=`:

      OPENAI_API_KEY=sk-...
      PINECONE_API_KEY=...
      COPERNICUS_CLIENT_ID=...
      COPERNICUS_CLIENT_SECRET=...
      LANGFUSE_PUBLIC_KEY=pk-lf-...
      LANGFUSE_SECRET_KEY=sk-lf-...
      LANGFUSE_BASE_URL=https://cloud.langfuse.com
      MODERATION=true
      FRONTEND_PORT=7860
      ASK_FIRST=true
      MAX_CLARIFICATIONS=2

      Do **not** add `LANGFUSE_ENVIRONMENT=development` (the server must use `production`).
      Never commit this file. It is already ignored by git.
- [ ] **A5. Set an OpenAI spending limit.** platform.openai.com → **Settings** → **Limits** →
      set a **monthly budget**, for example USD 5. This caps what the app can spend on AI calls.
      (It is a limit, not a charge. Testing and a demo usually cost well under USD 1–2.)

## Part B · Create the server (Azure Portal) · about 10 minutes

- [ ] **B1.** Go to portal.azure.com → search **Virtual machines** → **Create** →
      **Azure virtual machine**.
- [ ] **B2. Basics tab.** Fill in exactly:

      | Field | Choose |
      |---|---|
      | Resource group | **Create new** → `agrivibe-rg` |
      | Virtual machine name | `agrivibe-vm` |
      | Region | One close to you, e.g. *Southeast Asia* or *Central India* |
      | Availability options | No infrastructure redundancy required |
      | Security type | Standard |
      | Image | **Ubuntu Server 24.04 LTS – x64 Gen2** |
      | VM architecture | **x64** (not Arm64) |
      | Size | **B2ats v2** or **B1s** (marked "Free services eligible") |
      | Authentication type | **SSH public key** |
      | Username | `azureuser` |
      | SSH public key source | **Generate new key pair**, key name `agrivibe-key` |
      | Public inbound ports | Allow selected ports → **SSH (22)** |

- [ ] **B3. Disks tab.** OS disk type **Premium SSD**, size **64 GiB (P6)**. Tick **Delete with VM**.
- [ ] **B4. Networking tab.** Leave the defaults. Tick **Delete public IP and NIC when VM is deleted**.
- [ ] **B5. Monitoring tab.** Boot diagnostics → **Disable**.
- [ ] **B6. Review + create.** Read the cost summary: it should show free or credit-covered items
      only. Click **Create**.
- [ ] **B7. Download the key.** Click **Download private key and create resource**. Move the file
      to `C:\Users\<your-name>\.ssh\agrivibe-key.pem`. **Azure shows this only once.**
- [ ] **B8.** When it says "Your deployment is complete", click **Go to resource** and copy the
      **Public IP address**. This is your `<VM-IP>`.

## Part C · Open only the app port (Azure Portal) · 3 minutes

- [ ] **C1.** In your VM → **Networking** → **Network settings** → **Create port rule** →
      **Inbound port rule**: Source **Any**, Destination port ranges **7860**, Protocol **TCP**,
      Action **Allow**, Name `Allow-AgriVibe-7860` → **Add**.
- [ ] **C2.** Click the existing **SSH** rule → change **Source** to **My IP address** → **Save**.
- [ ] **C3.** Do **not** open ports 8000, 8001 or 8002.

You should see two inbound rules: SSH (your IP only) and 7860 (anyone).

## Part D · Connect to the server (PowerShell on your PC) · 2 minutes

- [ ] **D1.** Protect the key file (Windows refuses a key that others can read):

```powershell
icacls "$env:USERPROFILE\.ssh\agrivibe-key.pem" /inheritance:r /grant:r "$($env:USERNAME):(R)"
```

- [ ] **D2.** Connect (replace `<VM-IP>`):

```powershell
ssh -i "$env:USERPROFILE\.ssh\agrivibe-key.pem" azureuser@<VM-IP>
```

Type `yes` the first time. You should see a prompt like `azureuser@agrivibe-vm:~$`.
Every command in Part E runs here, on the server.

## Part E · Set up the server · about 10 minutes

- [ ] **E1. Install Docker.** Copy and paste this whole block:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker azureuser
exit
```

- [ ] **E2.** Connect again (repeat D2), then check:

```bash
docker compose version
```

You should see version **2.24 or newer**.

- [ ] **E3. Add swap memory** (the free server has only 1 GB of memory):

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

You should see `Swap: 4.0Gi`.

- [ ] **E4. Download the project's Compose files:**

```bash
git clone -b ghcr-images https://github.com/AshenCPerera/agrivibes.git
cd agrivibes
```

- [ ] **E5. Copy your `.env` to the server.** Open a **second PowerShell window on your PC**
      (keep the server one open) and run:

```powershell
cd "C:\Platfrom One\Final Projcet SLIM\agrivibes"
scp -i "$env:USERPROFILE\.ssh\agrivibe-key.pem" .env azureuser@<VM-IP>:~/agrivibes/.env
```

- [ ] **E6.** Back in the **server** window, protect the file and check the key names (this shows
      names only, never your secret values):

```bash
chmod 600 .env
cut -d= -f1 .env
```

You should see all 11 names from step A4.

## Part F · Start AgriVibe · about 5 minutes

- [ ] **F1.** On the server:

```bash
cd ~/agrivibes
export AGRIVIBE_TAG=ghcr-images
docker compose -f compose.yaml -f compose.ghcr.yaml pull
docker compose -f compose.yaml -f compose.ghcr.yaml up -d
```

- [ ] **F2.** Wait 2–3 minutes, then check:

```bash
docker compose -f compose.yaml -f compose.ghcr.yaml ps
```

You should see four services (fieldsat, market, backend, frontend), each **Up (healthy)**.
If one is not, look at its log, for example:

```bash
docker compose -f compose.yaml -f compose.ghcr.yaml logs --tail 50 fieldsat
```

(FieldSat failing usually means the Copernicus keys in `.env` are missing or wrong.)

- [ ] **F3.** In your browser open **http://<VM-IP>:7860**. You should see the AgriVibe chat.

## Part G · Check every requirement (keep screenshots for your report)

- [ ] **G1. Live data.** Ask *"Should I fertilise SL-PADDY-MINNERIYA this week?"*. The answer shows
      satellite and rain numbers. It may take up to 2 minutes; that is expected.
- [ ] **G2. Case 1.** Ask *"What was the price of Nadu rice last week?"*. You get a price in LKR/kg,
      labelled as made-up demo data.
- [ ] **G3. Case 5.** Ask *"Should I spray?"*. AgriVibe asks you one question: which field.
- [ ] **G4. Only the frontend is public.** In PowerShell on your PC:

```powershell
Test-NetConnection <VM-IP> -Port 7860
Test-NetConnection <VM-IP> -Port 8000
Test-NetConnection <VM-IP> -Port 8001
```

You should see `TcpTestSucceeded : True` for 7860, and `False` for 8000 and 8001.

- [ ] **G5. Production settings.** On the server:

```bash
docker compose -f compose.yaml -f compose.ghcr.yaml exec backend printenv LANGFUSE_ENVIRONMENT
docker compose -f compose.yaml -f compose.ghcr.yaml exec backend sh -c "tr '\0' ' ' < /proc/1/cmdline"
```

You should see `production`, and a `uvicorn …` command with **no** `--reload`.

- [ ] **G6. Langfuse traces.** cloud.langfuse.com → **Tracing** → filter **Environment** =
      **production**. Your questions from G1–G3 appear there.

## Part H · Cost protection · 5 minutes

- [ ] **H1. Azure budget alert** (the Azure version of the "AWS budget alert" in the spec).
      Portal → search **Budgets** → **Add**: Name `agrivibe-budget`, Reset period **Monthly**,
      Amount **1** (USD) → Next → alert conditions **Actual 50 %, 80 %, 100 %** → your e-mail → **Create**.

      This is a **warning amount, not a charge**. On the free tier your cost stays USD 0, so you
      should never get the e-mail. If you do, something is not free and you can fix it at once.

- [ ] **H2. OpenAI limit** set in step A5.
- [ ] **H3. When not demoing**, you may stop the server from the **Portal** (VM → **Stop**).
      Stopping from the Portal stops compute billing. Do not use `sudo shutdown` inside Linux:
      that still counts. After starting it again, the app restarts by itself.
      (The public IP may change after a stop unless you set it to **Static** in the IP settings.)

**What it costs:** the server and disk are free for 12 months; the public IP may cost a few dollars
a month, which your Azure credit covers; GHCR, GitHub Actions, Pinecone Starter, Langfuse Hobby and
Copernicus are free; OpenAI is pay per use (cents for testing), capped by your limit.

## Part I · After the assessment (teardown plan)

- [ ] **I1.** Portal → **Resource groups** → `agrivibe-rg` → **Delete resource group** → type the
      name → **Delete**. This removes the server, disk, IP and network together.
- [ ] **I2.** Replace (rotate) the keys that were on the server: OpenAI, Pinecone, Langfuse, Copernicus.
- [ ] **I3.** A few days later, check **Cost Management** shows no new charges. Then delete the budget.

---

## If you change the code later

1. Push to GitHub and wait for **Publish images** to turn green.
2. On the server:

```bash
cd ~/agrivibes && git pull
export AGRIVIBE_TAG=ghcr-images
docker compose -f compose.yaml -f compose.ghcr.yaml pull
docker compose -f compose.yaml -f compose.ghcr.yaml up -d
```

## Requirement checklist (for your report)

| Specification requirement | How it is met | Step |
|---|---|---|
| EC2 or an equivalent virtual server | Azure Linux VM | B |
| Runs the fork's `compose.yaml`: frontend, backend, FieldSat on live data, plus case services | `compose.yaml` with `compose.ghcr.yaml` (images from GHCR); FieldSat live with Copernicus keys; `market` service (Case 1); Ask First inside the backend (Case 5) | E4, F, G1–G3 |
| Only the frontend is public | Only `frontend` has a published port in `compose.yaml`; firewall allows 7860 only | C, G4 |
| SSH restricted to your IP only | SSH rule source = My IP address | C2 |
| Backend and FieldSat reachable inside the Compose network only | No published ports, no firewall rules for 8000/8001/8002 | C3, G4 |
| Secrets in a `.env` on the server, never in the repo or image | `.env` is git-ignored and excluded from images; copied by `scp`; `chmod 600` | A4, E5, E6 |
| No auto-reload | All containers start without `--reload` | G5 |
| `LANGFUSE_ENVIRONMENT=production` | Set by `compose.yaml`; not overridden in `.env` | A4, G5 |
| Proxy / load balancer timeout of at least 180 s | No proxy in front; the frontend waits up to 180 s; Azure's idle timeout is 4 minutes | G1 |
| Langfuse traces from the deployed system | Langfuse keys in the server `.env` | A3, G6 |
| Spending limit on the OpenAI key | OpenAI monthly budget | A5 |
| Budget alert (AWS → Azure) | Azure budget with e-mail alerts | H1 |
| Plan to tear down after assessment | Delete the resource group, rotate keys | I |
