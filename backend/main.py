from fastapi import FastAPI, Depends, HTTPException, Security, Request, UploadFile, File, BackgroundTasks
from fastapi.responses import StreamingResponse
import os
import shutil
import uuid
import asyncio
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from pydantic import BaseModel as PydanticBase
from typing import Optional
from datetime import datetime, timedelta
from database import engine, Base, get_db
from sqlalchemy import or_, and_, func
import models
import llm_agent
import rag
import re
import json

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

import smtplib
from email.message import EmailMessage

def send_email_notification(subject: str, body: str, recipient: str):
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASS")
    if not smtp_user or not smtp_pass:
        print("SMTP credentials not configured. Skipping email.")
        return
        
    try:
        msg = EmailMessage()
        msg.set_content(body)
        msg["Subject"] = subject
        msg["From"] = smtp_user
        msg["To"] = recipient

        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        print(f"Email sent successfully to {recipient}")
    except Exception as e:
        print(f"Failed to send email: {e}")

# --- Rate Limiting ---
RATE_LIMIT_CACHE = {}
RATE_LIMIT_MAX = 20
RATE_LIMIT_WINDOW_SECS = 60

def check_rate_limit(request: Request):
    ip = request.client.host if request.client else "127.0.0.1"
    now = datetime.now()
    
    # Initialize cache for IP
    if ip not in RATE_LIMIT_CACHE:
        RATE_LIMIT_CACHE[ip] = []
        
    # Clean up old timestamps outside the window
    RATE_LIMIT_CACHE[ip] = [t for t in RATE_LIMIT_CACHE[ip] if now - t < timedelta(seconds=RATE_LIMIT_WINDOW_SECS)]
    
    if len(RATE_LIMIT_CACHE[ip]) >= RATE_LIMIT_MAX:
        raise HTTPException(
            status_code=429,
            detail="Rate limit reached. Wait 60 seconds."
        )
        
    RATE_LIMIT_CACHE[ip].append(now)

# Create tables
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Smartbridge AI Agent Platform API")

# Mount the static files for uploads
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

# Enable CORS for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:5175",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Security setup
security = HTTPBearer()

# Token -> User mapping for MVP
VALID_TOKENS = {
    "admin-token-123": {"username": "admin", "displayName": "Admin", "role": "admin"},
    "employee-token-456": {"username": "employee", "displayName": "Employee", "role": "employee"},
    "ravi-token-789": {"username": "ravi", "displayName": "Ravi Sharma", "role": "employee"},
    "ananya-token-012": {"username": "ananya", "displayName": "Ananya Patel", "role": "employee"},
}

def get_current_user(request: Request):
    token = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ")[1]
    else:
        token = request.query_params.get("token")
        
    user = VALID_TOKENS.get(token) if token else None
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user

_app_loop = None
CHAT_SESSION_MIGRATION_KEY = "chat_session_backfill_v2"
SESSION_SPLIT_MINUTES = 30


def _parse_message_timestamp(raw_ts):
    if isinstance(raw_ts, datetime):
        return raw_ts
    if isinstance(raw_ts, str):
        # SQLite stores timestamps like "2026-03-09 11:37:48.590664"
        try:
            return datetime.fromisoformat(raw_ts)
        except ValueError:
            return None
    return None


def run_chat_session_migration():
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"))
        already_applied = conn.execute(
            text("SELECT 1 FROM schema_migrations WHERE name = :name"),
            {"name": CHAT_SESSION_MIGRATION_KEY}
        ).first()
        if already_applied:
            return

        # Ensure session_id column + index exist.
        try:
            conn.execute(text("ALTER TABLE chat_messages ADD COLUMN session_id VARCHAR;"))
        except Exception:
            # Column likely already exists.
            pass
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chat_messages_session_id ON chat_messages (session_id);"))

        legacy_rows = conn.execute(
            text(
                """
                SELECT id, user_id, role, timestamp
                FROM chat_messages
                WHERE session_id IS NULL OR session_id = 'legacy-session-0'
                ORDER BY user_id ASC, timestamp ASC, id ASC
                """
            )
        ).fetchall()

        current_user = None
        current_session_id = None
        previous_ts = None

        for row_id, user_id, role, timestamp_raw in legacy_rows:
            ts = _parse_message_timestamp(timestamp_raw)

            start_new_session = False
            if user_id != current_user:
                start_new_session = True
                previous_ts = None
            elif current_session_id is None:
                start_new_session = True
            elif role == "user" and ts and previous_ts and (ts - previous_ts) > timedelta(minutes=SESSION_SPLIT_MINUTES):
                start_new_session = True
            elif role == "user" and previous_ts is None:
                start_new_session = True

            if start_new_session:
                current_session_id = str(uuid.uuid4())

            conn.execute(
                text("UPDATE chat_messages SET session_id = :session_id WHERE id = :id"),
                {"session_id": current_session_id, "id": row_id}
            )

            current_user = user_id
            if ts:
                previous_ts = ts

        conn.execute(
            text("INSERT INTO schema_migrations (name, applied_at) VALUES (:name, :applied_at)"),
            {"name": CHAT_SESSION_MIGRATION_KEY, "applied_at": datetime.utcnow().isoformat()}
        )


@app.on_event("startup")
def on_startup():
    global _app_loop
    _app_loop = asyncio.get_running_loop()

    # One-time session-id backfill for legacy messages.
    try:
        run_chat_session_migration()
    except Exception:
        # Migration errors should not prevent API startup.
        pass

sse_clients = set()

def broadcast_event_sync(event_type: str, payload: dict):
    if not _app_loop:
        return
    message = json.dumps({"type": event_type, "payload": payload})
    for queue in list(sse_clients):
        try:
            _app_loop.call_soon_threadsafe(queue.put_nowait, message)
        except Exception:
            pass

@app.get("/api/events")
async def sse_events(request: Request, current_user: dict = Depends(get_current_user)):
    queue = asyncio.Queue()
    sse_clients.add(queue)

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=2.0)
                    yield f"data: {message}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            sse_clients.discard(queue)
            
    return StreamingResponse(event_generator(), media_type="text/event-stream")

# Hardcoded users for MVP auth (Login endpoints)
USERS = {
    "admin": {"password": "admin123", "displayName": "Admin", "role": "admin", "token": "admin-token-123"},
    "employee": {"password": "emp123", "displayName": "Employee", "role": "employee", "token": "employee-token-456"},
    "ravi": {"password": "ravi123", "displayName": "Ravi Sharma", "role": "employee", "token": "ravi-token-789"},
    "ananya": {"password": "ananya123", "displayName": "Ananya Patel", "role": "employee", "token": "ananya-token-012"},
}


class LoginRequest(PydanticBase):
    username: str
    password: str

@app.post("/api/login")
def handle_login(request: LoginRequest):
    user = USERS.get(request.username)
    if not user or user["password"] != request.password:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    return {
        "token": user["token"],
        "username": request.username,
        "displayName": user["displayName"],
        "role": user["role"]
    }

@app.get("/api/tasks", response_model=list[models.TaskResponse])
def read_tasks(skip: int = 0, limit: int = 100, assignee: Optional[str] = None, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        # Optimization: Use joinedload for comments to avoid N+1 queries if we get more complex,
        # but for now lazy loading is fine since SQLite is fast.
        query = db.query(models.TaskDB)
        if assignee:
            query = query.filter(models.TaskDB.assignee == assignee)
        tasks = query.order_by(models.TaskDB.created_at.desc()).offset(skip).limit(limit).all()
        # Ensure comments are loaded
        for task in tasks:
            task.comments = db.query(models.TaskCommentDB).filter(models.TaskCommentDB.task_id == task.id).order_by(models.TaskCommentDB.timestamp.desc()).all()
        return tasks
    except Exception as e:
        print(f"Error fetching tasks: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch tasks")

@app.post("/api/tasks", response_model=models.TaskResponse)
def create_task(task: models.TaskCreate, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        db_task = models.TaskDB(**task.model_dump())
        db.add(db_task)
        db.commit()
        db.refresh(db_task)
        db_task.comments = []
        task_resp = models.TaskResponse.model_validate(db_task).model_dump(mode="json")
        broadcast_event_sync("task_created", task_resp)
        print(f"NOTIFICATION: New task '{db_task.title}' assigned to {db_task.assignee}.")
        
        # Determine recipient - simplified for prototyping to use the sender's own auth smtp email
        recipient_email = os.getenv("SMTP_USER")
        if recipient_email:
            subject = f"[Smartbridge] New Task Assigned: {db_task.title}"
            body = f"Hello,\n\nA new task '{db_task.title}' has been assigned to {db_task.assignee} by {current_user.get('displayName', 'User')}.\n\nDescription: {db_task.description or 'No description provided.'}\n\nPlease check the Smartbridge platform for more details."
            background_tasks.add_task(send_email_notification, subject, body, recipient_email)
            
        return db_task
    except Exception as e:
        db.rollback()
        print(f"Error creating task: {e}")
        raise HTTPException(status_code=500, detail="Failed to create task")

@app.put("/api/tasks/{task_id}", response_model=models.TaskResponse)
def update_task(task_id: int, task_update: models.TaskUpdate, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        db_task = db.query(models.TaskDB).filter(models.TaskDB.id == task_id).first()
        if not db_task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        update_data = task_update.model_dump(exclude_unset=True)
        for key, value in update_data.items():
            setattr(db_task, key, value)
        
        db.commit()
        db.refresh(db_task)
        db_task.comments = db.query(models.TaskCommentDB).filter(models.TaskCommentDB.task_id == task_id).order_by(models.TaskCommentDB.timestamp.desc()).all()
        
        task_resp = models.TaskResponse.model_validate(db_task).model_dump(mode="json")
        broadcast_event_sync("task_updated", task_resp)
        print(f"NOTIFICATION: Task {task_id} updated. Status: {db_task.status}")
        
        recipient_email = os.getenv("SMTP_USER")
        if recipient_email:
            subject = f"[Smartbridge] Task Updated: {db_task.title}"
            body = f"Hello,\n\nThe task '{db_task.title}' has been updated to status '{db_task.status}'.\nAssignee: {db_task.assignee}\n\nPlease check the Smartbridge platform for more details."
            background_tasks.add_task(send_email_notification, subject, body, recipient_email)
            
        return db_task
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error updating task: {e}")
        raise HTTPException(status_code=500, detail="Failed to update task")

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        db_task = db.query(models.TaskDB).filter(models.TaskDB.id == task_id).first()
        if not db_task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        # Also delete all associated comments
        db.query(models.TaskCommentDB).filter(models.TaskCommentDB.task_id == task_id).delete()
        
        db.delete(db_task)
        db.commit()
        broadcast_event_sync("task_deleted", {"task_id": task_id})
        print(f"NOTIFICATION: Task {task_id} deleted.")
        return {"success": True, "message": "Task deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error deleting task: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete task")


@app.post("/api/tasks/{task_id}/comments", response_model=models.TaskCommentResponse)
def add_task_comment(task_id: int, comment: models.TaskCommentCreate, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        db_task = db.query(models.TaskDB).filter(models.TaskDB.id == task_id).first()
        if not db_task:
            raise HTTPException(status_code=404, detail="Task not found")
            
        new_comment = models.TaskCommentDB(
            task_id=task_id,
            author_name=comment.author_name,
            comment=comment.comment
        )
        db.add(new_comment)
        db.commit()
        db.refresh(new_comment)
        
        db_task.comments = db.query(models.TaskCommentDB).filter(models.TaskCommentDB.task_id == task_id).order_by(models.TaskCommentDB.timestamp.desc()).all()
        task_resp = models.TaskResponse.model_validate(db_task).model_dump(mode="json")
        broadcast_event_sync("task_updated", task_resp)
        
        recipient_email = os.getenv("SMTP_USER")
        if recipient_email:
            subject = f"[Smartbridge] New Comment on Task: {db_task.title}"
            body = f"Hello,\n\nA new comment was added to the task '{db_task.title}' by {comment.author_name}:\n\n\"{comment.comment}\"\n\nPlease check the Smartbridge platform for more details."
            background_tasks.add_task(send_email_notification, subject, body, recipient_email)
            
        return new_comment
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error adding comment: {e}")
        raise HTTPException(status_code=500, detail="Failed to add comment")

@app.get("/api/chat/sessions", response_model=list[models.ChatMessageSessionResponse])
def get_chat_sessions(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        from sqlalchemy import func
        # We need distinct session_ids, and we can use the first message of the session as a title
        sessions = db.query(
            models.ChatMessageDB.session_id,
            func.min(models.ChatMessageDB.timestamp).label("start_time"),
            func.max(models.ChatMessageDB.timestamp).label("last_time")
        ).filter(
            models.ChatMessageDB.user_id == current_user["username"],
            models.ChatMessageDB.session_id.isnot(None)
        ).group_by(models.ChatMessageDB.session_id).order_by(func.max(models.ChatMessageDB.timestamp).desc()).all()
        
        results = []
        for session_id, start_time, last_time in sessions:
            # Get the first user message for title to keep it simple
            first_msg = db.query(models.ChatMessageDB).filter(
                models.ChatMessageDB.session_id == session_id,
                models.ChatMessageDB.user_id == current_user["username"],
                models.ChatMessageDB.role == 'user'
            ).order_by(models.ChatMessageDB.timestamp.asc()).first()
            
            title = "New Conversation"
            if first_msg and first_msg.content:
                title = first_msg.content[:40] + ("..." if len(first_msg.content) > 40 else "")
                
            results.append({
                "session_id": session_id,
                "title": title,
                "last_message_timestamp": last_time
            })
            
        return results
    except Exception as e:
        print(f"Error fetching chat sessions: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch chat sessions")


@app.post("/api/chat/sessions", response_model=models.ChatSessionCreateResponse)
def create_chat_session(current_user: dict = Depends(get_current_user)):
    # Session is lightweight; it is persisted once first message is saved.
    return {"session_id": str(uuid.uuid4())}


@app.get("/api/chat/history", response_model=list[models.ChatMessageResponse])
def get_chat_history(session_id: Optional[str] = None, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        query = db.query(models.ChatMessageDB).filter(models.ChatMessageDB.user_id == current_user["username"])
        
        if session_id:
            query = query.filter(models.ChatMessageDB.session_id == session_id)
        else:
            # Default to the latest non-null session to avoid mixing multiple conversations together.
            latest_session_row = db.query(models.ChatMessageDB.session_id).filter(
                models.ChatMessageDB.user_id == current_user["username"],
                models.ChatMessageDB.session_id.isnot(None)
            ).order_by(models.ChatMessageDB.timestamp.desc()).first()

            if latest_session_row and latest_session_row[0]:
                query = query.filter(models.ChatMessageDB.session_id == latest_session_row[0])
            else:
                # Fallback for legacy rows created before session tracking.
                query = query.filter(models.ChatMessageDB.session_id.is_(None))
            
        messages = query.order_by(models.ChatMessageDB.timestamp.desc()).limit(100).all()
        return list(reversed(messages))
    except Exception as e:
        print(f"Error fetching chat history: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch chat history")


@app.post("/api/chat/message", response_model=models.ChatMessageResponse)
def create_chat_message(message: models.ChatMessageCreate, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        resolved_session_id = message.session_id or str(uuid.uuid4())
        db_message = models.ChatMessageDB(
            session_id=resolved_session_id,
            user_id=current_user["username"],
            role=message.role,
            content=message.content
        )
        db.add(db_message)
        db.commit()
        db.refresh(db_message)
        return db_message
    except Exception as e:
        db.rollback()
        print(f"Error saving chat message: {e}")
        raise HTTPException(status_code=500, detail="Failed to save chat message")


@app.post("/api/chat")
async def chat_endpoint(request: llm_agent.ChatRequest, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db), _: None = Depends(check_rate_limit)):
    try:
        session_id = request.session_id
        if not session_id:
            import uuid
            session_id = str(uuid.uuid4())
            
        newest_user_msg = ""
        # Save the newest user message if present
        if request.messages and request.messages[-1].role == 'user':
            newest_user_msg = request.messages[-1].content
            user_msg = models.ChatMessageDB(
                session_id=session_id,
                user_id=current_user["username"],
                role="user",
                content=newest_user_msg
            )
            db.add(user_msg)
            db.commit()

        # RAG context retrieval
        if newest_user_msg:
            db_chunks = db.query(models.KnowledgeChunkDB).all()
            if db_chunks:
                relevant_chunks = rag.retrieve_relevant_chunks(newest_user_msg, db_chunks)
                if relevant_chunks:
                    knowledge_context = "Relevant Knowledge Base Information:\n\n" + "\n\n---\n\n".join(relevant_chunks) + "\n\nUse the above information to help answer the user's question if relevant."
                    request.messages[-1].content = f"{knowledge_context}\n\nUser query: {newest_user_msg}"

        reply = await llm_agent.call_groq_api(request)
        
        # Remove <think>...</think> blocks from models like DeepSeek R1
        reply = re.sub(r'<think>.*?</think>', '', reply, flags=re.DOTALL).strip()
        
        match = re.search(r'```json\s*(\{.*?\})\s*```', reply, re.DOTALL)
        if match:
            try:
                intent_data = json.loads(match.group(1))
                intent = intent_data.get("intent")
                status = intent_data.get("status", "Pending")
                if status not in ["Pending", "In Progress", "Completed"]:
                    status = "Pending"
                    
                if intent == "create_task":
                    new_task = models.TaskDB(
                        title=intent_data.get("title") or "New Task",
                        description=intent_data.get("description"),
                        assignee=intent_data.get("assignee") or "Unassigned",
                        status=status
                    )

                    try:
                        due = intent_data.get("due_date")
                        if due and due != "null":
                            new_task.due_date = datetime.strptime(due, "%Y-%m-%d")
                    except ValueError:
                        pass
                    
                    db.add(new_task)
                    db.commit()
                    db.refresh(new_task)
                    new_task.comments = []
                    
                    # Clean up reply
                    reply = reply[:match.start()].strip()
                    if not reply:
                        reply = f"✅ Task '{new_task.title}' has been created and assigned to {new_task.assignee}."
                    print(f"NOTIFICATION: Chat created task '{new_task.title}'.")
            except json.JSONDecodeError:
                pass

        # Save the assistant reply
        assistant_msg = models.ChatMessageDB(
            session_id=session_id,
            user_id=current_user["username"],
            role="assistant",
            content=reply
        )
        db.add(assistant_msg)
        db.commit()

        return {"reply": reply, "session_id": session_id}
    except Exception as e:
        print(f"Chat endpoint error: {e}")
        return {"reply": "I encountered an error processing your request. Please try again."}

@app.get("/api/available-models")
async def get_models(current_user: dict = Depends(get_current_user)):
    available_models = await llm_agent.get_available_models()
    return {"models": available_models}

@app.get("/api/health")
def health_check():
    return {"status": "ok", "version": "2.1.0"}

@app.post("/api/knowledge/upload")
async def upload_knowledge(file: UploadFile = File(...), current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        file_path = os.path.join(UPLOAD_DIR, file.filename)
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        text = rag.extract_text(file_path, file.filename)
        if not text.strip():
            raise HTTPException(status_code=400, detail="Could not extract text from file")
            
        doc = models.KnowledgeDocumentDB(filename=file.filename)
        db.add(doc)
        db.commit()
        db.refresh(doc)
        
        chunks = rag.chunk_text(text)
        if chunks:
            embeddings = rag.get_embeddings_batch(chunks)
            for chunk_txt, emb in zip(chunks, embeddings):
                db_chunk = models.KnowledgeChunkDB(
                    document_id=doc.id,
                    content=chunk_txt,
                    embedding_json=json.dumps(emb)
                )
                db.add(db_chunk)
            db.commit()
            
        return {"success": True, "message": f"Processed {len(chunks)} chunks"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error uploading file: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to process file")

@app.post("/api/upload_attachment")
async def upload_attachment(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    try:
        ext = file.filename.split(".")[-1] if "." in file.filename else ""
        unique_name = f"{uuid.uuid4().hex}.{ext}" if ext else uuid.uuid4().hex
        file_path = os.path.join(UPLOAD_DIR, unique_name)
        
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        return {"filename": file.filename, "url": f"/uploads/{unique_name}"}
    except Exception as e:
        print(f"Error uploading attachment: {e}")
        raise HTTPException(status_code=500, detail="Failed to upload attachment")


# --- Team Chat Endpoints ---

@app.post("/api/chat/send", response_model=models.TeamMessageResponse)
def send_chat_message(message: models.TeamMessageCreate, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        sender_id = current_user["username"].strip().lower()
        receiver_id = message.receiver_id.strip().lower()
        db_message = models.TeamMessageDB(
            sender_id=sender_id,
            receiver_id=receiver_id,
            content=message.content,
            timestamp=datetime.utcnow()
        )
        db.add(db_message)
        db.commit()
        db.refresh(db_message)
        
        msg_resp = models.TeamMessageResponse.model_validate(db_message).model_dump(mode="json")
        broadcast_event_sync("team_message", msg_resp)
        return db_message
    except Exception as e:
        db.rollback()
        print(f"Error sending chat message: {e}")
        raise HTTPException(status_code=500, detail="Failed to send message")

@app.get("/api/team-chat/unread")
def get_unread_counts(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        current_username = current_user["username"].strip().lower()
        results = db.query(
            models.TeamMessageDB.sender_id,
            func.count(models.TeamMessageDB.id)
        ).filter(
            func.lower(models.TeamMessageDB.receiver_id) == current_username,
            models.TeamMessageDB.is_read == False
        ).group_by(models.TeamMessageDB.sender_id).all()
        
        return {str(sender_id).lower(): count for sender_id, count in results}
    except Exception as e:
        print(f"Error fetching unread counts: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch unread counts")

@app.get("/api/chat/messages/{user_id}", response_model=list[models.TeamMessageResponse])
def get_chat_messages(user_id: str, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        current_username = current_user["username"].strip().lower()
        target_username = user_id.strip().lower()
        messages = db.query(models.TeamMessageDB).filter(
            or_(
                and_(
                    func.lower(models.TeamMessageDB.sender_id) == current_username,
                    func.lower(models.TeamMessageDB.receiver_id) == target_username
                ),
                and_(
                    func.lower(models.TeamMessageDB.sender_id) == target_username,
                    func.lower(models.TeamMessageDB.receiver_id) == current_username
                )
            )
        ).order_by(models.TeamMessageDB.timestamp.asc()).all()
        return messages
    except Exception as e:
        print(f"Error fetching chat messages: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch messages")

@app.post("/api/team-chat/{target_username}/read")
def mark_messages_read(target_username: str, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        current_username = current_user["username"].strip().lower()
        sender_username = target_username.strip().lower()
        db.query(models.TeamMessageDB).filter(
            func.lower(models.TeamMessageDB.sender_id) == sender_username,
            func.lower(models.TeamMessageDB.receiver_id) == current_username,
            models.TeamMessageDB.is_read == False
        ).update({"is_read": True})
        db.commit()
        return {"success": True}
    except Exception as e:
        db.rollback()
        print(f"Error marking messages as read: {e}")
        raise HTTPException(status_code=500, detail="Failed to mark as read")


@app.get("/api/knowledge", response_model=list[models.KnowledgeDocumentResponse])
def get_knowledge(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(models.KnowledgeDocumentDB).order_by(models.KnowledgeDocumentDB.uploaded_at.desc()).all()

@app.delete("/api/knowledge/{doc_id}")
def delete_knowledge(doc_id: int, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        doc = db.query(models.KnowledgeDocumentDB).filter(models.KnowledgeDocumentDB.id == doc_id).first()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        # Explicit delete of chunks
        db.query(models.KnowledgeChunkDB).filter(models.KnowledgeChunkDB.document_id == doc_id).delete()
        db.delete(doc)
        db.commit()
        return {"success": True}
    except Exception as e:
        print("Error deleting document:", e)
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete document")

@app.get("/api/settings", response_model=models.UserSettingsResponse)
def get_user_settings(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = db.query(models.UserSettingsDB).filter(models.UserSettingsDB.username == current_user["username"]).first()
    if not settings:
        settings = models.UserSettingsDB(username=current_user["username"], notification_preference="email")
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings

@app.put("/api/settings", response_model=models.UserSettingsResponse)
def update_user_settings(settings_update: models.UserSettingsUpdate, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = db.query(models.UserSettingsDB).filter(models.UserSettingsDB.username == current_user["username"]).first()
    if not settings:
        settings = models.UserSettingsDB(username=current_user["username"])
        db.add(settings)
        
    settings.notification_preference = settings_update.notification_preference
    db.commit()
    db.refresh(settings)
    return settings
