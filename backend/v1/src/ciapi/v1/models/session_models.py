from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field
from uuid import UUID

class Session(BaseModel):
    id: str
    title: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_activity: datetime = Field(default_factory=datetime.utcnow)
    status: str = "active"  # active, expired, closed
    system_prompt: Optional[str] = None  # Custom system prompt for this session
    metadata: dict = Field(default_factory=dict)

class Message(BaseModel):
    session_id: str
    type: str  # user, assistant, system, error
    content: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    metadata: Optional[dict] = Field(default_factory=dict)

    @classmethod
    def from_db_record(cls, session_id: str, node: dict) -> 'Message':
        # Handle metadata stored as string in Neo4j
        metadata_str = node.get("metadata", "{}")
        try:
            import ast
            metadata = ast.literal_eval(metadata_str) if isinstance(metadata_str, str) else metadata_str
        except:
            metadata = {}
            
        return cls(
            session_id=session_id,
            type=node["type"],
            content=node["content"],
            timestamp=node["timestamp"].to_native(),
            metadata=metadata
        )

class SessionCreate(BaseModel):
    id: str
    title: Optional[str] = None
    metadata: Optional[dict] = None

class SessionUpdate(BaseModel):
    title: Optional[str] = None
    status: Optional[str] = None
    last_activity: Optional[datetime] = None

class SessionResponse(BaseModel):
    id: str
    title: Optional[str] = None
    status: str
    created_at: datetime
    last_activity: datetime

class MessageCreate(BaseModel):
    type: str
    content: str
    metadata: Optional[dict] = None