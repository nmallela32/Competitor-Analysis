<<<<<<< HEAD
# Market Intelligence

[![Python](https://img.shields.io/badge/Python-3.12-blue)](https://www.python.org/)
[![React](https://img.shields.io/badge/React.js-18.2.0-blue)](https://reactjs.org/)
[![Node.js](https://img.shields.io/badge/Node.js-22.19.0-green)](https://nodejs.org/)
[![Neo4j](https://img.shields.io/badge/Neo4j-5.19.0-brightgreen)](https://neo4j.com/)
[![License](https://img.shields.io/badge/License-Closed%20Source-red)]()

**Market Intelligence**  is an AI-powered market data collection application - telecom carrier's device, deal and plan information - that automates data extraction to provides AI-driven insights and comparisons.

---

## Table of Contents

- [Overview](#overview)  
- [Tech Stack](#tech-stack)  
- [Project Structure](#project-structure)  
- [Architecture Diagram](#architecture-diagram)  
- [Key Components](#key-components)  
- [Setup & Installation](#setup--installation)    
- [Troubleshooting](#troubleshooting)  
- [Contributing](#contributing)  
- [License](#license)  

---

## Overview

Market Intelligence automates telecom data collection through combination of:

- Crawling carrier websites using **crawl4ai**
- Parsing and normalizing plan data with **BeautifulSoup**
- Browser simulation using **playwright** for collection of data
- Crawling carrier websites and extracting data using configured **LLM** (Gemini or openAI)  
- Storing structured data in **Neo4j** with embeddings of 3072 or 1536 dimensions for semantic search.  
- RAG based semantic search using **langchain** and the embeddings  
- A reactjs based web UI for querying the data - traditional filters and NLP q&A

---
## Tech Stack

| Layer             | Technology |
|------------------|------------|
| Backend           | Python, FastAPI |
| Frontend          | React.js, Node.js |
| Database          | Neo4j (Graph + Vector Index) |
| Scraping          | crawl4ai (Playwright) + BeautifulSoup |
| AI/ML             | AI Embeddings, LangChain, RAG |
| Containerization  | Docker |

---

## Project Structure

```
Market-Intelligence/
│
├── backend/v1/                     # The root of all Python code for crawler/scrapper, router, agent
├── frontend/v1/                    # The root of the ReactJS application
├── base-docker/v1/                 # Base Docker build for CI/CD
├── setupenv.sh                     # Initial environment setup script (Ubuntu 24.04)
├── prunner.sh                      # Docker orchestration helper
├── loader.bat                      # Windows convenience script to run scrapper/crawler
├── docker-compose-app.yml          # Docker Compose for backend/frontend services
├── docker-compose-db.yml           # Docker Compose for database services
├── docker-compose-scrapper.yml     # Docker Compose for scrapper/crawler
├── docker-compose-scraperx.yml     # Docker Compose for scrapper with xvfb
├── .env
└── README.md

Other files are to be ignored.  TODO: clean up the project to remove all unused folders/source code etc.
```


## Architecture Diagram

```
+-------------------+      +-------------------+      +-------------------+
|                   |      |                   |      |                   |
|  User/Frontend    | ---> |  API Layer        | ---> |  TelecomComparison|
|                   |      |                   |      |      Agent        |
+-------------------+      +-------------------+      +-------------------+
                                                           |
                                                           v
+-------------------+      +-------------------+      +-------------------+
|                   |      |                   |      |                   |
|  crawl4ai         | ---> |  BeautifulSoup    | ---> |  Plan Extraction  |
| (browser scraping)|      | (HTML parsing)    |      |  & Normalization  |
+-------------------+      +-------------------+      +-------------------+
                                                           |
                                                           v
+-------------------+      +-------------------+      +-------------------+
|                   |      |                   |      |                   |
|  Neo4j Database   | <--- |  Neo4j Python     | <--- |  Save/Query Plans |
| (Graph DB +       |      |  Driver           |      |                   |
|  Vector Index)    |      |                   |      |                   |
+-------------------+      +-------------------+      +-------------------+
                                                           |
                                                           v
+-------------------+      +-------------------+      +-------------------+
|                   |      |                   |      |                   |
|  OpenAIEmbeddings | ---> |  LangChain        | ---> |  RAG (Retrieval-  |
| (text to vector)  |      | (Vector search,   |      | Augmented         |
|                   |      |  LLM orchestration|      | Generation)       |
+-------------------+      +-------------------+      +-------------------+

```

- **crawl4ai:** Automates browser actions (via Playwright), runs custom JavaScript, scrapes telecom websites for plan data.
- **BeautifulSoup:** Parses HTML returned by crawl4ai, finds plan elements, extracts text and details.
- **TelecomComparisonAgent:** Orchestrates scraping, extraction, normalization, and database operations.
- **Neo4j Database:** Stores plans, carriers, locations, and embeddings as graph nodes and relationships. Also hosts a vector index for similarity search.
- **Neo4j Python Driver:** Connects Python code to Neo4j, runs Cypher queries, manages sessions.
- **OpenAIEmbeddings:** Converts plan descriptions into high-dimensional vectors for semantic search.
- **LangChain:** Manages vector search (via Neo4jVector), - connects to OpenAI LLMs, builds RAG chains for answering user questions using retrieved context.
- **RAG:** (Retrieval-Augmented Generation): Uses vector search to find relevant plans, then feeds them as context to the LLM for accurate, fact-based answers.


## Key Components

- **Web Scrapers:** 
  Modular and carrier-specific Python scrapers for AT&T, Verizon, T-Mobile.Each scraper extracts plans, pricing, and offer data directly from source websites.

- **React Frontend:**  Provides an interactive dashboard for managing scraping tasks, visualizing market data, and triggering AI-driven workflows.

- **FastApi:** Serves as the high-performance asynchronous backend framework. Handles REST APIs for agent orchestration, scraping requests, and data delivery between services.
                           
## Setup & Installation

1. **Clone the repository:**
   ```sh
   git clone https://github.com/InfiniteAITeam/Market-Intelligence.git
   cd Market-Intelligence
   ```

2. **Setup environment (Ubuntu 24.04 recommended):**
  First and foremost a Ubuntu 24.04 environment is the necessity.  It shall work with any Unix/Docker combo but
  this has been developed with Ubuntu 24.04 on WSL2 with docker-ce

   ```sh
   ./setupenv.sh
   ```
   - Sets up a rootless docker environment and pulls required base images

3. **Prepare environment variables:**
   - Edit `.env` with your Neo4j and OpenAI credentials.
   - Edit a `.env_windows` file if the need is to run the scrapper
   in windows with neo4j hosted in docker.
   - refer to the `.env_windows` file to check the available parameters
   that can be used to tailore the execution of the scrapper.
   - refer to docker-compose-scrapperx.yml for an explanation of various parameters that can be controlled
   - the .env file overrides the OS level settings.  So if OS level ABCD is set to 1 and then in .env file ABCD is set to 2, the value of ABCD will be 2.

4. **Build and run with the runner script:**
   ```sh
   # Build the base image
   ./prunner.sh bbi 
   ./prunner.sh bbix
   ```
   bbi this builds ci/agenticai base image that is used in appup and scrapperup command
   bbix this builds ci/agenticaixvfb base image that is used in scrapperxup command

5. **Typical Docker Orchestrations:**
  One needs to run at a minimum two docker compose orchestrated environments - the database and the scrapper/application
  <project-name> is crucial as the database, scrapper and the application all will share the networks/volumes/containers within
  that project

   ```sh
   # Neo4j database:
   ./prunner.sh dbup <project-name #abc>
   ```
   This brings up the NEO4J database

   ```sh
    # Run scrapper and save data to the database:
   ./prunner.sh scrapperxup <project-name #abc>
   ```
   This will run the scrapper.  This is expected to be run daily.  The code will need to be updated to be able to run in 
   periodically at any arbitrary interval less than a day.  Per day this should work fine or even per week with mostly no changes

   ```sh
   # Backend and frontend services:
   ./prunner.sh appup <project-name #abc>
   ```

6. **Variations**
   - **scrapperup:** Runs scrapper using Dockerfile without virtual display. NOT RECOMMENDED. Playwright behavior is 
  comparatively beteer with XVFB based execution
   
7. **Windows Convenience**
   - Use loader.bat to run the scrapper/crawler on Windows.
   - Ensure .env values are properly set for Windows environment - the best bet is to create a separate .env_windows file and then
   specify the CI_ENV_WINDOWS_FILE pointig to that file.
## Data Management Operations

Use these utility operations for managing data transfer between systems or environments.

  | **Operation** | **Description** |
  | :------------- | :--------------- |
  | **Neo4j Export Command** | Exports data from the source system (e.g., Neo4j) and stores it in a file or target location. |
  | **Neo4j Import Command** | Imports previously exported data into the destination system (e.g., Neo4j). |

---

### Neo4j Export Command
 ```sh
  # The command that exports the Neo4j database to a dump file.  

  docker run --rm \
  --volume ${PROJECT_NAME}_neo4jdata:/data \
  -v ${EXPORT_PATH:-./dbdump}/${PROJECT_NAME}:/export/${PROJECT_NAME} \
  --entrypoint /bin/bash \
  neo4j:${NEO4J_VERSION:-5.19-community} \
  -c "neo4j-admin database dump --verbose --to-path=/export/${PROJECT_NAME} ${DB_NAME:-neo4j}"
 ```
Replace `<projname>` with the name of the project you used when running commands like `dbup`, `appup`, or `scrapperxup`.

### Neo4j Import Command
 ```sh
  # The command that imports a previously exported Neo4j database dump

  docker run --rm \
  -v /var/lib/docker/volumes/${VOLUME_NAME}/_data:/data \
  -v $(pwd):/import \
  neo4j:${NEO4J_VERSION:-5} \
  neo4j-admin database load ${DB_NAME:-neo4j} \
  --from-path=/import \
  --overwrite-destination=true
 ```
---
**IMPORTANT-**  Go through the yml, .env files and then understand the various environmental and command line parameters
to fine tune them as per the need.

---
## Troubleshooting

- **Neo4j connection issues**  
  - Verify that Neo4j is running.  
  - Check the credentials (username, password, URI) in the `.env` file.  
  - Ensure the Neo4j port (default 7687) is accessible.

- **Module import errors**  
  - Make sure `PYTHONPATH` is set correctly if running locally.  
  - In Docker, the working directory `/app` is already in `PYTHONPATH`.  
  - Ensure all dependencies are installed: `pip install -r requirements.txt`.

- **Docker container issues**  
  - Ensure Docker is installed and running.  
  - Use `docker ps` to verify running containers.  
  - Check logs using `docker logs <container_name>` for errors.

- **Check Docker directory ownership and permissions**
- Run these commands as root or with `sudo`:
  ```sh
  sudo ls -ld /var/lib/docker
  sudo ls -ld /var/lib/docker/volumes
  ```
- Expected correct permissions:
  ```sh
  drwx--x--x root root /var/lib/docker
  drwx------ root root /var/lib/docker/volumes
  ```
- If not matching expected result, use:
  ```sh
  sudo chown -R root:root /var/lib/docker
  sudo chmod 711 /var/lib/docker
  sudo chmod 700 /var/lib/docker/volumes
  sudo systemctl restart docker
  ```


- **Frontend issues**  
  - Make sure Node.js and npm are installed.  
  - Run `npm install` before `npm start`.  
  - Clear browser cache if the UI does not reflect updates.

- **Network or CORS issues**  
  - Ensure the backend API is running at the correct port (`8880`).  
  - Verify frontend API calls match the backend endpoint.

- **OpenAI API errors**  
  - Check your OpenAI API key in `.env`.  
  - Ensure you have sufficient quota and proper access to the models used.

---

## License

© 2025 Infinite. All rights reserved.

This project is **closed source** and may not be redistributed or modified without explicit permission from Infinite.  

For inquiries regarding usage, contribution, or licensing, please contact the project maintainers.



=======

