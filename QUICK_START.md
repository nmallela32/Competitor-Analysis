# Market Intelligence - Quick Start Guide

This guide explains how to set up and run the entire application using Docker Compose, assuming you have cloned this repository.

---

## 1. Prerequisites
- **Docker** and **Docker Compose** installed on your system
- (Optional) Git, if you want to clone the repository

---

## 2. Clone the Repository
If you haven't already:
```bash
git clone <your-repo-url>
cd Competitor-Analysis
```

---

## 3. Prepare Environment Variables
- Copy `.env.example` to `.env` (or edit `.env` directly if present)
- Fill in your credentials (Neo4j, OpenAI, etc.)

Example:
```bash
cp .env.example .env
# Edit .env with your editor
```

---

## 4. Build and Start the Application
Run the following command from the root of the repository:
```bash
docker-compose -f docker-compose-app.yml -p ci up --build -d
```
- This will build the backend and frontend images (if not already built) and start the containers.

---

## 5. Access the Application
- **Frontend:** http://localhost:3000
- **Backend API:** http://localhost:8880 (or the port mapped in your docker-compose-app.yml)

---

## 6. Stopping the Application
To stop and remove the containers:
```bash
docker-compose -f docker-compose-app.yml -p ci down
```

---

## 7. Troubleshooting
- If you get a port conflict, change the port mapping in `docker-compose-app.yml`.
- Ensure your `.env` file is correctly configured.
- For more details, see the main README.md.

---

## 8. Updating the Application
- Pull the latest changes from the repository:
  ```bash
  git pull
  ```
- Rebuild and restart the containers:
  ```bash
  docker-compose -f docker-compose-app.yml -p ci up --build -d
  ```

---

**Enjoy using Market Intelligence!**
