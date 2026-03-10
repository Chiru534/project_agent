# Smartbridge AI Agent Platform v2.1 (Stabilized)

An internal enterprise-grade platform for AI-powered team collaboration, task management, and workspace automation.

## 🚀 Key Features

### 💬 AI Chat Assistant
- **Enterprise Polished UI:** Chat interface with bubble animations, typing indicators, and auto-scroll.
- **Model Flexibility:** Dynamic model selection from Groq (Llama 3.3, Mixtral, Qwen, DeepSeek R1).
- **Persistence:** Chat history is saved locally per user (`localStorage`).
- **Intelligence:** Natural language task creation (e.g., "Assign a task to Ravi to update the API docs by Friday").
- **Server Persistence:** End-to-end chat persistence routing straight into SQLite `chat_messages` tables enforcing dynamic rehydration per user natively.
- **Reliability:** Robust error handling for rate limits (429), model unavailability (404), and network issues with user-friendly toasts.

### 📋 Task Manager
- **Dynamic Views:** Tabs for Pending, In Progress, and Completed tasks with real-time counters.
- **Deep Editing:** Click any task card to open a full edit modal (Title, Description, Assignee, Status, Due Date).
- **Comments:** Add comments to tasks — persisted to the SQLite database with author name and timestamp.
- **Team Integration:** Assignee avatars and colors synced with the Global Team Directory.
- **Search & Filter:** Instant search across titles, descriptions, and assignees.
- **File Attachments:** Attach any standard web document internally stored natively towards explicit routing URIs linked gracefully upon UI load.
- **Real-Time Synergy (SSE):** Active Server-Sent Event implementations bypassing heavy loops handling instantaneous state reflection matching creations, updates, and deletes natively.

### 👥 Team Directory
- **Workspace Visibility:** View all team members, their roles, departments, and contact info.
- **Interactive Filtering:** Search for members and click "View Tasks" to instantly filter the Task Manager for that specific person.
- **Premium Aesthetics:** Card-based layout with hover effects and selection states.

### 🔐 Security & UX
- **Identity:** Token-based authentication (admin/employee presets).
- **Access Control:** All API endpoints protected with Bearer token authentication.
- **Performance:** Component lazy-loading and optimized rendering using Framer Motion.
- **Design System:** Full Shadcn/UI integration with dynamic Dark Mode support.
- **Error Handling:** Global error boundary, Axios interceptors for 401/500, and per-action toast feedback.

### 📈 Dashboard & Settings
- **Dashboard Overview:** Live metrics detailing total tasks across statuses alongside recent logs natively synced via Server-Sent Events.
- **Settings Panel:** Direct toggle interfaces enabling users to configure Notification routing (Email vs Slack).

### 🧠 Knowledge Base (RAG)
- **Document Ingestion:** Upload PDF, TXT, and DOCX files directly from the UI.
- **Contextual Awareness:** Extracted data chunks vector embedded via `all-MiniLM-L6-v2` expanding context horizons within AI chat prompts dynamically.
- **Asset Management:** Users maintain, append, or delete referenced context easily.

## 🛠 Technology Stack
- **Frontend:** React 19, Vite, TypeScript, Tailwind CSS 4, Framer Motion, Lucide Icons, Sonner.
- **Backend:** FastAPI (Python), SQLAlchemy, SQLite, Groq Cloud API.

## 🏁 Getting Started

### Backend
1. `cd backend`
2. Create a Python virtual environment: `python -m venv venv`
3. Activate it: `venv\Scripts\activate` (Windows) or `source venv/bin/activate` (macOS/Linux)
4. Install dependencies: `pip install fastapi uvicorn sqlalchemy httpx python-dotenv pydantic`
5. **Create your `.env` file:**
   ```
   cp .env.example .env
   ```
   Then edit `.env` and add your Groq API key:
   ```
   GROQ_API_KEY=your_groq_api_key_here
   ```
6. Start the server: `python -m uvicorn main:app --reload --port 8000`

### Frontend
1. `cd frontend`
2. `npm install`
3. `npm run dev`

The frontend will be available at `http://localhost:5173` and the backend at `http://localhost:8000`.

## 🛡 Authentication
For demo purposes, use these credentials:
- **Admin:** `admin` / `admin123`
- **Employee:** `employee` / `emp123`

All API endpoints (except `/api/login` and `/api/health`) require a `Bearer` token in the `Authorization` header.

## ⚠️ Known Limitations
- Background task processors needed bridging pure Slack delivery configurations currently saved locally as state overrides.
- SQLite is limited in handling high concurrency. For production/multi-user scenarios, consider migrating to PostgreSQL.
