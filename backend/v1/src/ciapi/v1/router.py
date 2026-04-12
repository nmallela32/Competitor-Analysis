from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks, Header
from typing import List, Optional, Dict, Any
from uuid import UUID, uuid4
import logging
import os
from datetime import datetime, date, timedelta
from pydantic import BaseModel

from starlette.requests import Request
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from httpx import Client as httpx_client
from logging import getLogger, Logger, basicConfig
import uvicorn

from cicore.v1.agent import Agent
from cicore.v1 import get_model_api_key, ModelProvider
from ciutils.v1.utils import check_neo4j_availability
from fastapi.middleware.cors import CORSMiddleware

from langchain.schema import HumanMessage, AIMessage

from .models.session_models import (
    Session,
    SessionCreate,
    SessionUpdate,
    SessionResponse,
    Message,
    MessageCreate,
)
from .session_manager import Neo4jSessionManager

# Initialize logging
logger = getLogger(__name__)
basicConfig(level="INFO")

# Pydantic models for request/response
class QAPromptUpdate(BaseModel):
    prompt: str
    options: Optional[Dict[str, Any]] = None

class PromptRequest(BaseModel):
    question: str
    structured: bool = False

# Global variables
agent: Optional[Agent] = None
session_manager: Optional[Neo4jSessionManager] = None

def get_session_manager():
    """Get or initialize session manager"""
    global session_manager
    if session_manager is None:
        session_manager = Neo4jSessionManager(
            uri=os.getenv("NEO4J_URI", "bolt://neo4j:7687"),
            username=os.getenv("NEO4J_USERNAME", "neo4j"),
            password=os.getenv("NEO4J_PASSWORD", "neo4jpwd")
        )
    return session_manager

def initialize():
    """Initialize application dependencies"""
    check_neo4j_availability(os.getenv("NEO4J_HTTP_URL", "http://127.0.0.1:7474"))
    
    # Initialize Agent
    global agent
    agent = Agent(
        os.getenv("NEO4J_URI", "bolt://neo4j:7687"),
        os.getenv("NEO4J_USERNAME", "neo4j"),
        os.getenv("NEO4J_PASSWORD", "neo4jpwd")
    )
    logger.info("Creating AI analysis system...")
    agent.createRAG()
    
    # Initialize session manager
    get_session_manager()
    logger.info("Session manager initialized")

# Initialize FastAPI app
app = FastAPI(
    title="Market Intelligence API",
    description="API for Market Intelligence with session management",
    on_startup=[initialize]
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Session Management Endpoints
@app.post("/api/sessions", response_model=SessionResponse)
async def create_session(
    session_data: SessionCreate,
    background_tasks: BackgroundTasks,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Create a new session"""
    try:
        created_session = session_manager.create_session(session_data.id, session_data.title)
        # Schedule cleanup of expired sessions
        background_tasks.add_task(session_manager.cleanup_expired_sessions)
        return created_session
    except Exception as e:
        logger.error(f"Error creating session: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/sessions/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: UUID,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Get session by ID"""
    try:
        session = session_manager.get_session(str(session_id))
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        return session
    except Exception as e:
        logger.error(f"Error retrieving session: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.put("/api/sessions/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: UUID,
    session_update: SessionUpdate,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Update session"""
    try:
        updated_session = session_manager.update_session(session_id, session_update)
        if not updated_session:
            raise HTTPException(status_code=404, detail="Session not found")
        return updated_session
    except Exception as e:
        logger.error(f"Error updating session: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/api/sessions/{session_id}")
async def delete_session(
    session_id: UUID,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Delete session"""
    try:
        success = session_manager.delete_session(session_id)
        if not success:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"status": "success", "message": "Session deleted"}
    except Exception as e:
        logger.error(f"Error deleting session: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/sessions/{session_id}/messages", response_model=List[Message])
async def get_session_messages(
    session_id: UUID,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Get all messages for a session"""
    try:
        logger.info(f"Retrieving messages for session {session_id}")
        messages = session_manager.get_session_messages(str(session_id))
        if messages is None:
            logger.warning(f"No messages found for session {session_id}")
            raise HTTPException(status_code=404, detail="Session not found")
            
        # Log message types and counts for debugging
        message_types = {}
        for msg in messages:
            message_types[msg.type] = message_types.get(msg.type, 0) + 1
        logger.info(f"Retrieved message counts by type: {message_types}")
        
        return messages
    except Exception as e:
        logger.error(f"Error retrieving messages for session {session_id}: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/sessions/{session_id}/messages", response_model=Message)
async def add_message(
    session_id: UUID,
    message_data: MessageCreate,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Add a message to a session"""
    try:
        message = Message(session_id=str(session_id), **message_data.dict())
        added_message = session_manager.add_message(message)
        if not added_message:
            raise HTTPException(status_code=404, detail="Session not found")
        return added_message
    except Exception as e:
        logger.error(f"Error adding message: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/sessions/{session_id}/prompt")
async def handle_session_prompt(
    session_id: UUID,
    request: PromptRequest,
    session_manager: Neo4jSessionManager = Depends(get_session_manager)
):
    """Handle a prompt within a session"""
    try:
        logger.info("Step 1: Getting session")
        session = session_manager.get_session(str(session_id))
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        logger.info("Step 2: Saving user message")
        try:
            user_message = Message(session_id=str(session_id), type="user", content=request.question)
            saved_user_message = session_manager.add_message(user_message)
            logger.info(f"User message saved with ID: {saved_user_message}")
        except Exception as e:
            logger.error(f"Failed to save user message: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail="Failed to save user message")

        logger.info("Step 3: Getting chat history")
        chat_history = session_manager.get_session_messages(str(session_id))
        formatted_history = []
        for msg in chat_history:
            if msg.type == "user":
                formatted_history.append({"role": "user", "content": msg.content})
            elif msg.type == "assistant":
                formatted_history.append({"role": "assistant", "content": msg.content})

        logger.info("Step 4: Asking agent")
        if request.structured:
            answer = agent.ask_question_with_verification_structured(request.question, chat_history=formatted_history)
            assistant_message_content = answer.get("narration", str(answer))
        else:
            answer = agent.ask_question_with_verification(request.question, chat_history=formatted_history)
            assistant_message_content = answer
    
        logger.info("Step 5: Saving assistant message")
        try:
            # Ensure we have valid content for the assistant message
            if isinstance(answer, dict):
                content = answer.get("narration", str(answer))
                metadata = {
                    "data": answer.get("data", []),
                    "details": answer.get("details", [])
                }
            else:
                content = str(answer) if answer is not None else ""
                metadata = {}
                
            assistant_message = Message(
                session_id=str(session_id),
                type="assistant",
                content=content,
                metadata=metadata,
                timestamp=datetime.utcnow()  # Ensure timestamp is set
            )
            
            saved_assistant_message = session_manager.add_message(assistant_message)
            logger.info(f"Assistant message saved with ID: {saved_assistant_message}")
        except Exception as e:
            logger.error(f"Failed to save assistant message: {str(e)}", exc_info=True)
            # Still return the answer even if saving fails
            logger.warning("Returning answer despite message save failure")
    
        logger.info("Step 6: Returning answer")
        return {"answer": answer}
    except Exception as e:
        logger.error(f"Error in handle_session_prompt: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")


@app.get("/api/hotdeals", response_model=None)
async def handle_hotdeals(request: Request, session_id: Optional[str] = Header(None, alias="X-Session-ID")):
      try:
          answer = await agent.get_todays_phone_deals_rag()
          return JSONResponse({"answer": answer})
      except Exception as e:
          logger.error(f"Server Error in handle_hotdeals: {e}") 
          return JSONResponse({"error": "Internal Server Error during deal processing"}, status_code=500)

 
@app.post("/api/home/plans", response_model=None)
async def get_all_plans(request: Request, session_id: Optional[str] = Header(None, alias="X-Session-ID")):
     answer = agent.get_all_plans()
     return JSONResponse({"allPlans": answer})
 
@app.post("/api/home/searchplans", response_model=None)
async def search_plans(request: Request, session_id: Optional[str] = Header(None, alias="X-Session-ID")):
     data = await request.json()
     answer = agent.search_plans(data["searchInput"])
     return JSONResponse({"searchResults": answer})

@app.post("/api/home/compareplans", response_model=None)
async def compare_plans(request: Request, session_id: Optional[str] = Header(None, alias="X-Session-ID")):
     data = await request.json()
     answer = agent.compareplans(
         data["fromDate"],
         data["toDate"],
         data.get("carrier"),
         data.get("location"),
         data.get("priceMin"),
         data.get("priceMax")
     )
     return JSONResponse({"comparisonResults": answer})
 
@app.post("/api/home/get_deals", response_model=None)
async def get_deals(request: Request, session_id: Optional[str] = Header(None, alias="X-Session-ID")):
    """Retrieve promotional deals with flexible filters."""
    try:
        try:
            data = await request.json()
        except Exception:
            data = {}

        fromDate = data.get("fromDate")
        toDate = data.get("toDate")
        location = data.get("location")
        carrier = data.get("carrier")
        brand = data.get("brand")
        model = data.get("model")

        answer = agent.get_phone_deals(
            fromDate=fromDate,
            toDate=toDate,
            location=location,
            carrier=carrier,
            brand=brand,
            model=model
        )

        return JSONResponse({"status": "success", "deals": answer})

    except Exception as e:
        logger.exception("Error fetching phone deals")
        return JSONResponse(
            {"status": "error", "detail": str(e)},
            status_code=500
        )

@app.post("/api/home/get_device", response_model=None)
async def get_device(request: Request, session_id: Optional[str] = Header(None, alias="X-Session-ID")):
    try:
        try:
            data = await request.json()
        except Exception:
            data = {}

        answer = agent.get_devices(
            data.get("fromDate"),
            data.get("toDate"),
            data.get("model"),
            data.get("storage_gb"),
            data.get("carrier"),
            data.get("location"),
            data.get("priceMin"),
            data.get("priceMax"),
            data.get("brand")
        )
        return JSONResponse({"status": "success", "devices": answer})

    except Exception as e:
        logger.error(f"Error fetching devices: {str(e)}")
        return JSONResponse({"status": "error", "detail": str(e)}, status_code=500)

@app.post("/api/insights/promo-activity")
async def promo_activity_endpoint(request: Request):
    data = await request.json()
    brand = data.get("brandFilter")
    city = data.get("cityFilter")
    model = data.get("modelFilter")

    if "fromdate" in data and "todate" in data:
        start_date = data["fromdate"]
        end_date = data["todate"]
        result = agent.get_promo_activity(
            start_date=start_date,
            end_date=end_date,
            brand=brand,
            city=city,
            model=model
        )
        return JSONResponse({"status": "success", "data": result})

    elif "period" in data:
        period = data["period"]
        result = agent.get_promo_activity_by_brand(
            period=period,
            brand=brand,
            city=city,
            model=model
        )
        return JSONResponse({"status": "success", "data": result})

    elif not data or data.get("listType") == "city":
        cities = agent.get_all_cities()
        return JSONResponse({
            "status": "success",
            "data": {"group_by": "city_list", "data": cities}
        })
                    
@app.post("/api/home/top_deals")
async def top_deals(request: Request):
    try:
        try:
            data = await request.json()
        except Exception:
            data = {}
        carrier = data.get("carrier", "")
        today = data.get("today", "")       
        if not today:
            today = date.today().isoformat()            
        deals = agent.get_top_deals_today(today=today, carrier=carrier)
        
        if not deals:
            return JSONResponse(
                {"message": f"No top deals found on or before {today}"},
                status_code=200
            )            
        return JSONResponse({"deals": deals})
    except Exception as e:
        return JSONResponse(
            {"error": "Internal Server Error fetching top deals"},
            status_code=500
        )

@app.get("/api/qa-prompt")
async def get_qa_prompt(session_id: Optional[str] = None, reset: bool = False):
    """
    Get the current system part of the QA prompt template.
    
    Args:
        session_id: Optional session ID to get session-specific prompt
        reset: If True, resets to default prompt for the session
    """
    try:
        prompt = agent.get_system_prompt(session_id, reset)
        return JSONResponse({
            "prompt": prompt,
            "session_id": session_id,
            "is_default": session_id is None
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.put("/api/qa-prompt")
async def update_qa_prompt(prompt_update: QAPromptUpdate, session_id: Optional[str] = None):
    """
    Update the system part of the QA prompt template.
    
    Args:
        prompt_update: The prompt update data
        session_id: Optional session ID to update session-specific prompt
    """
    try:
        if not prompt_update.prompt or not prompt_update.prompt.strip():
            raise HTTPException(status_code=400, detail="Prompt cannot be empty")
        
        success = agent.update_qa_prompt(prompt_update.prompt, session_id)
        if success:
            return JSONResponse({
                "status": "success",
                "message": f"QA prompt updated successfully for {'session ' + session_id if session_id else 'default'}",
                "prompt": agent.get_system_prompt(session_id),
                "session_id": session_id,
                "is_default": session_id is None
            })
        else:
            raise HTTPException(status_code=400, detail="Failed to update QA prompt")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error updating QA prompt: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Server error: {str(e)}")

def _parse_arguments():
    from argparse import ArgumentParser
    import sys
    parser = ArgumentParser(
        description="A script that runs a server with specified configurations."
    )

    parser.add_argument(
        '--port',
        type=int,
        default=8880,
        help="The port number for the server to listen on."
    )

    choices = ['debug', 'info', 'warning', 'error', 'critical']
    choices.extend([s.upper() for s in choices])

    parser.add_argument(
        '--loglevel',
        type=str,
        default='info',
        choices=choices,
        help="The logging level for the server."
    )

    parser.add_argument(
        '--dev',
        type=bool,
        default=False,
        help="Should the server start in development mode to reload on changes."
    )

    # Parse the arguments from the command line
    args = parser.parse_args(sys.argv[1:])
    return args

def _main(app):
    load_dotenv()
    args = _parse_arguments()
    basicConfig(level=args.loglevel.upper(), 
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True)
    global logger
    logger = getLogger(__name__)
    uvicorn.run("ciapi.v1.router:app" if args.dev else app, 
        host="0.0.0.0", port=args.port, 
        reload=True if args.dev else False,
        log_config=None, log_level=args.loglevel.lower())

if __name__ == "__main__":
    _main(app)