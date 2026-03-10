from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Boolean
from datetime import datetime, timezone
from database import Base
from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List, Literal

# SQLAlchemy Models
class TaskDB(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, index=True)
    description = Column(String, nullable=True)
    assignee = Column(String, index=True)
    due_date = Column(DateTime, nullable=True)
    status = Column(String, default="Pending")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

class TaskCommentDB(Base):
    __tablename__ = "task_comments"

    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), index=True)
    author_name = Column(String)
    comment = Column(String)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class ChatMessageDB(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, index=True, nullable=True)
    user_id = Column(String, index=True)
    role = Column(String)
    content = Column(String)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class KnowledgeDocumentDB(Base):
    __tablename__ = "knowledge_documents"
    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String, index=True)
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

class KnowledgeChunkDB(Base):
    __tablename__ = "knowledge_chunks"
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True)
    content = Column(String)
    embedding_json = Column(String)

class UserSettingsDB(Base):
    __tablename__ = "user_settings"
    username = Column(String, primary_key=True, index=True)
    notification_preference = Column(String, default="email")

class TeamMessageDB(Base):
    __tablename__ = "team_messages"
    id = Column(Integer, primary_key=True, index=True)
    sender_id = Column(String, index=True)
    receiver_id = Column(String, index=True)
    content = Column(String)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    is_read = Column(Boolean, default=False)

# Pydantic Schemas
class TaskBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=100, json_schema_extra={"strip_whitespace": True})
    description: Optional[str] = Field(None, max_length=500, json_schema_extra={"strip_whitespace": True})
    assignee: str = Field(..., min_length=1, max_length=50, json_schema_extra={"strip_whitespace": True})
    due_date: Optional[datetime] = None
    status: str = "Pending"

class TaskCreate(TaskBase):
    pass

class TaskUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=100, json_schema_extra={"strip_whitespace": True})
    description: Optional[str] = Field(None, max_length=500, json_schema_extra={"strip_whitespace": True})
    assignee: Optional[str] = Field(None, min_length=1, max_length=50, json_schema_extra={"strip_whitespace": True})
    due_date: Optional[datetime] = None
    status: Optional[str] = None

class TaskCommentBase(BaseModel):
    task_id: int
    author_name: str = Field(..., min_length=1, max_length=50, json_schema_extra={"strip_whitespace": True})
    comment: str = Field(..., min_length=1, max_length=1000, json_schema_extra={"strip_whitespace": True})

class TaskCommentCreate(BaseModel):
    author_name: str = Field(..., min_length=1, max_length=50, json_schema_extra={"strip_whitespace": True})
    comment: str = Field(..., min_length=1, max_length=1000, json_schema_extra={"strip_whitespace": True})

class TaskCommentResponse(TaskCommentBase):
    id: int
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)

class TaskResponse(TaskBase):
    id: int
    created_at: datetime
    updated_at: datetime
    comments: List[TaskCommentResponse] = []

    model_config = ConfigDict(from_attributes=True)

class ChatMessageBase(BaseModel):
    role: str
    content: str

class ChatMessageCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000, json_schema_extra={"strip_whitespace": True})
    role: Literal["user", "assistant"] = "user"
    session_id: Optional[str] = None

class ChatMessageResponse(ChatMessageBase):
    id: int
    user_id: str
    session_id: Optional[str] = None
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)

class ChatSessionCreateResponse(BaseModel):
    session_id: str

class ChatSessionCloseRequest(BaseModel):
    session_id: str

class ChatMessageSessionResponse(BaseModel):
    session_id: str
    title: str
    last_message_timestamp: datetime

    model_config = ConfigDict(from_attributes=True)

class KnowledgeDocumentResponse(BaseModel):
    id: int
    filename: str
    uploaded_at: datetime

    model_config = ConfigDict(from_attributes=True)

class UserSettingsResponse(BaseModel):
    username: str
    notification_preference: str

    model_config = ConfigDict(from_attributes=True)

class UserSettingsUpdate(BaseModel):
    notification_preference: str

class TeamMessageCreate(BaseModel):
    receiver_id: str
    content: str
    
class TeamMessageResponse(BaseModel):
    id: int
    sender_id: str
    receiver_id: str
    content: str
    timestamp: datetime
    is_read: bool

    model_config = ConfigDict(from_attributes=True)

class UnreadCountResponse(BaseModel):
    unread_count: int
