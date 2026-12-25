# CSUSB Capstone: IronBark

For our Spring 2026 capstone at California State University, San Bernardino, our four-person team built the network and the website of **IronBark Security Solutions**, a fictional cybersecurity company, in the university's cyber lab. We then prepared it for a red-team exercise.

**Course:** IST 4910 · **Team DOGPARK:** Habib Jahshan, Liam Pearson, Brandon Deane, and Danny Hernandez.

![Home page of the IronBark website](docs/screenshots/home.png)

## The lab network

Habib was responsible for the infrastructure, which was these three machines:

| Machine | What it ran | How it was set up |
| --- | --- | --- |
| **Database server** | Red Hat Enterprise Linux and MariaDB | Listens on one internal address. A firewall zone accepts the database port only from the web server. The website's account can read, add, and update records, but it cannot delete them or change tables. |
| **Web server** | Windows Server 2025, Python, and Flask | Set up to run the site with Waitress, a production Python web server, as a scheduled task that starts with the machine. |
| **Network monitor** | Kali Linux | Captures live traffic with tcpdump and saves it to a file for review. We tested it by running an nmap port scan and watching the scan appear. |

The machines lived in the campus lab. This repository holds the website, its database, and the setup guide; the Kali tools and the security testing agent that the site calls ClaWD are not included.

## The website

The website was a team effort. A visitor can:

| Feature | What it does |
| --- | --- |
| **Browse services and products** | Search and filter a catalog stored in the database. |
| **Ask for a recommendation** | Describe a business need and get an AI-assisted explanation of matching catalog items. |
| **Chat with ClaWD** | Ask the customer service assistant questions from any page. |
| **Check project status** | Look up a sample engagement with its code and email, and read a short summary. |
| **Contact the company** | Send an inquiry through a form that saves it to the database. |

| Catalog | Project status |
| --- | --- |
| ![Catalog page with search and filters](docs/screenshots/catalog.png) | ![Status page for a sample engagement](docs/screenshots/status.png) |

The company, its customers, its catalog, and the scan shown on the home page are made up for the course. The screenshots were taken without an AI key, so the status summary is the built-in fallback text.

## How the website is built

- **Python and Flask**, with **MariaDB** for the data.
- AI requests go through the backend, so visitors never receive the API key. Without a key, the rest of the site still works.
- Checks against forged form submissions, limits on repeated requests, parameterized database queries, and browser security headers.
- An IIS configuration is included as a second way to host the site on Windows Server.

## Run it locally

You need Python 3.11 or later and a MariaDB database, which is what the project ran on. The requirements also cover logging in to MySQL 8.

```bash
git clone https://github.com/Bighabz/CSUSB-Capstone.git
cd CSUSB-Capstone
python -m venv .venv
```

Activate `.venv` with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell. Then:

```bash
python -m pip install -r requirements.txt
python -c "from pathlib import Path; import shutil; p=Path('.env'); shutil.copyfile('.env.example',p) if not p.exists() else None"
```

1. Follow the [database steps](docs/APPLICATION.md#prepare-the-database) to create a demo database and an application user. The schema file recreates the demo tables.
2. Edit `.env`: set `FLASK_ENV=development`, a new `FLASK_SECRET_KEY`, your own `ADMIN_BASIC_USER` and `ADMIN_BASIC_PASS`, and your database connection. Add AI provider settings only if you want the AI features.
3. Start the site with `python app.py` and open **http://localhost:8000**.

To try the status page, use code `IB-2026-0042` with `cto@northridge-mfg.example`.

## Run the tests

```bash
python -m pip install pytest
python -m pytest
```

The tests use a fake database, so they need no server. They check the session token on every form, that visitor text never becomes part of the SQL, the rate limit, the admin password, and that error details stay on the server.

## Explore the source

| Area | Where to look |
| --- | --- |
| Pages and application routes | [app.py](app.py), [templates/](templates/), [static/](static/) |
| Database connection and sample data | [database/](database/) |
| Tests | [tests/](tests/) |
| Local setup and IIS hosting | [docs/APPLICATION.md](docs/APPLICATION.md), [web.config](web.config) |
| Our original plan | [docs/PRD.md](docs/PRD.md) |
| Configuration template | [.env.example](.env.example) |
