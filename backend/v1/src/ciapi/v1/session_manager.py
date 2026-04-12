from datetime import datetime, timedelta, timezone
from typing import Optional, List
import logging
from uuid import UUID

from neo4j import GraphDatabase
from .models.session_models import Session, Message, SessionUpdate

logger = logging.getLogger(__name__)

class Neo4jSessionManager:
    def __init__(self, uri: str, username: str, password: str):
        self.driver = GraphDatabase.driver(uri, auth=(username, password))
        self.session_timeout = timedelta(hours=24)  # Configure session timeout

    def close(self):
        self.driver.close()

    def _create_session_node(self, tx, session_id: str, title: Optional[str] = None):
        query = """
        CREATE (s:Session {
            id: $id,
            title: $title,
            created_at: datetime(),
            last_activity: datetime(),
            status: 'active'
        })
        RETURN s
        """
        result = tx.run(query, id=session_id, title=title or f"Session {session_id[:8]}")
        return result.single()

    def create_session(self, session_id: str, title: Optional[str] = None) -> Session:
        with self.driver.session() as session:
            result = session.execute_write(self._create_session_node, session_id, title)
            if result:
                node = result.get("s")
                return Session(
                    id=node["id"],
                    title=node["title"],
                    created_at=node["created_at"].to_native(),
                    last_activity=node["last_activity"].to_native(),
                    status=node["status"]
                )
            raise Exception("Failed to create session")

    def _update_session_activity(self, tx, session_id: str):
        query = """
        MATCH (s:Session {id: $id})
        SET s.last_activity = datetime()
        RETURN s
        """
        result = tx.run(query, id=session_id)
        return result.single()

    def update_session_activity(self, session_id: str):
        with self.driver.session() as session:
            session.execute_write(self._update_session_activity, session_id)

    def _create_message(self, tx, message: Message):
        # Validate session exists first
        check_session_query = """
        MATCH (s:Session {id: $session_id})
        RETURN s
        """
        session_result = tx.run(check_session_query, session_id=message.session_id).single()
        if not session_result:
            raise Exception(f"Session {message.session_id} not found")

        # Convert metadata to string representation
        metadata_str = "{}"
        if message.metadata:
            try:
                import json
                # Use json.dumps for reliable string representation
                metadata_str = json.dumps(message.metadata)
            except Exception as e:
                logger.error(f"Failed to serialize metadata: {str(e)}")
                metadata_str = "{}"
        
        query = """
        MATCH (s:Session {id: $session_id})
        CREATE (m:Message {
            id: randomUUID(),
            type: $type,
            content: $content,
            timestamp: datetime(),
            metadata: $metadata
        })
        CREATE (s)-[:HAS_MESSAGE]->(m)
        RETURN m
        """
        
        # Ensure content is a string
        content = str(message.content) if message.content is not None else ""
        
        result = tx.run(
            query,
            session_id=message.session_id,
            type=message.type,
            content=content,
            metadata=metadata_str
        )
        return result.single()

    def add_message(self, message: Message) -> Message:
        with self.driver.session() as session:
            result = session.execute_write(self._create_message, message)
            self.update_session_activity(message.session_id)
            if result:
                node = result.get("m")
                return Message.from_db_record(message.session_id, node)
            raise Exception("Failed to create message")

    def _get_session(self, tx, session_id: str):
        query = """
        MATCH (s:Session {id: $id})
        RETURN s
        """
        result = tx.run(query, id=session_id)
        record = result.single()
        if record:
            node = record.get("s")
            return Session(
                id=node["id"],
                title=node["title"],
                created_at=node["created_at"].to_native(),
                last_activity=node["last_activity"].to_native(),
                status=node["status"]
            )
        return None

    def get_session(self, session_id: str) -> Optional[Session]:
        with self.driver.session() as session:
            result = session.execute_read(self._get_session, session_id)
            if result and self._is_session_valid(result):
                return result
            return None

    def _is_session_valid(self, session: Session) -> bool:
        if session.status != "active":
            return False
        
        last_activity = session.last_activity
        if datetime.now(timezone.utc) - last_activity > self.session_timeout:
            self.expire_session(session.id)
            return False
        
        return True

    def _expire_session(self, tx, session_id: str):
        query = """
        MATCH (s:Session {id: $id})
        SET s.status = 'expired'
        RETURN s
        """
        tx.run(query, id=session_id)

    def expire_session(self, session_id: str):
        with self.driver.session() as session:
            session.execute_write(self._expire_session, session_id)

    def _get_sessions_for_cleanup(self, tx):
        """Get sessions that have exceeded the timeout period and return their IDs.
        
        Returns a list of session IDs that need cleanup.
        """
        query = """
        MATCH (s:Session)
        WHERE s.status = 'active' 
        AND duration.between(s.last_activity, datetime()).hours > $timeout_hours
        RETURN s.id as session_id
        ORDER BY s.last_activity
        """
        result = tx.run(
            query,
            timeout_hours=self.session_timeout.total_seconds() / 3600
        )
        return [record["session_id"] for record in result]

    def cleanup_expired_sessions(self):
        """Cleanup sessions that have exceeded the timeout period"""
        try:
            with self.driver.session() as session:
                # Get expired session IDs within the transaction
                expired_sessions = session.execute_read(self._get_sessions_for_cleanup)
                logger.info(f"Found {len(expired_sessions)} expired sessions to cleanup")
                
                # Process the collected sessions
                for session_id in expired_sessions:
                    try:
                        if session_id:  # Ensure we have a valid session ID
                            self.expire_session(session_id)
                            logger.debug(f"Expired session {session_id}")
                    except Exception as e:
                        logger.error(f"Error expiring session {session_id}: {str(e)}")
                        continue
                        
                return len(expired_sessions)  # Return number of processed sessions
        except Exception as e:
            logger.error(f"Error during session cleanup: {str(e)}")
            raise

    def _get_messages(self, tx, session_id: str) -> List[Message]:
        query = """
        MATCH (s:Session {id: $id})-[:HAS_MESSAGE]->(m:Message)
        WITH m
        ORDER BY m.timestamp ASC
        RETURN m {
            .id,
            .type,
            .content,
            .timestamp,
            .metadata
        }
        """
        results = tx.run(query, id=session_id)
        messages = []
        for record in results:
            try:
                node = record.get("m")
                logger.debug(f"Retrieved message: type={node.get('type')}, content={node.get('content')[:50]}...")
                message = Message.from_db_record(session_id, node)
                messages.append(message)
            except Exception as e:
                logger.error(f"Error processing message record: {str(e)}", exc_info=True)
                
        logger.info(f"Retrieved {len(messages)} messages for session {session_id}")
        return messages

    def get_session_messages(self, session_id: str) -> List[Message]:
        with self.driver.session() as session:
            return session.execute_read(self._get_messages, session_id)

    def _update_session(self, tx, session_id: str, update_data: SessionUpdate):
        query = """
        MATCH (s:Session {id: $id})
        SET s += $props
        RETURN s
        """
        props = update_data.dict(exclude_unset=True)
        if 'last_activity' in props and isinstance(props['last_activity'], datetime):
            props['last_activity'] = props['last_activity'].isoformat()

        result = tx.run(query, id=session_id, props=props)
        record = result.single()
        if record:
            return record.get("s")
        return None

    def update_session(self, session_id: UUID, update_data: SessionUpdate) -> Optional[Session]:
        with self.driver.session() as session:
            result = session.execute_write(self._update_session, str(session_id), update_data)
            if result:
                return Session(
                    id=result["id"],
                    title=result["title"],
                    created_at=result["created_at"].to_native(),
                    last_activity=result["last_activity"].to_native(),
                    status=result["status"]
                )
            return None

    def _delete_session(self, tx, session_id: str):
        query = "MATCH (s:Session {id: $id}) DETACH DELETE s"
        tx.run(query, id=session_id)
        
    def delete_session(self, session_id: UUID) -> bool:
        with self.driver.session() as session:
            existing_session = session.execute_read(self._get_session, str(session_id))
            if not existing_session:
                return False
            session.execute_write(self._delete_session, str(session_id))
            return True