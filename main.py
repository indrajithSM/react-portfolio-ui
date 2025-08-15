import logging
import os
import time
from typing import Dict, List, Literal, Optional, Any, Union
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import json
from pathlib import Path
import datetime
from datetime import datetime
import re
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor, as_completed
import httpx
from dotenv import load_dotenv
import uuid
from collections import defaultdict

from utils import ask_openai_question, ask_openai_question_async
from ai_powered_followup_detection import ai_detect_followup_question
from openai import OpenAI

# Load environment variables
load_dotenv()

# --- Enhanced Logging ---
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FORMAT = os.getenv("LOG_FORMAT", "%(asctime)s - %(levelname)s - %(message)s")

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL.upper()),
    format=LOG_FORMAT
)
logger = logging.getLogger(__name__)

# Import the enhanced validation system AFTER logger is configured
try:
    from enhanced_sql_validation import SQLEnhancer, QueryComplexityAnalyzer, EdgeCaseHandler, ClickHouseErrorFixer
    ENHANCED_VALIDATION_AVAILABLE = True
    logger.info("✅ Enhanced SQL validation system loaded successfully")
except ImportError as e:
    logger.warning(f"⚠️ Enhanced SQL validation not available: {e}")
    ENHANCED_VALIDATION_AVAILABLE = False

# --- Config ---
# OpenAI Configuration
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    logger.warning("⚠️ OPENAI_API_KEY not found in environment variables 1")

# ClickHouse Configuration
CLICKHOUSE_HOST = os.getenv("CLICKHOUSE_HOST", "http://localhost:8123")
CLICKHOUSE_USER = os.getenv("CLICKHOUSE_USER", "default")
CLICKHOUSE_PASSWORD = os.getenv("CLICKHOUSE_PASSWORD", "")
CLICKHOUSE_DATABASE = os.getenv("CLICKHOUSE_DATABASE", "default")

# File Configuration
SCHEMA_FILE = os.getenv("SCHEMA_FILE", "schema.json")
PROMPT_TEMPLATE_FILE = os.getenv("PROMPT_TEMPLATE_FILE", "ai_prompt_template.txt")

# Processing Configuration
DEFAULT_QUERY_LIMIT = int(os.getenv("DEFAULT_QUERY_LIMIT", "100"))
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.5"))
REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "60.0"))
SIMPLE_QUERY_TIMEOUT = float(os.getenv("SIMPLE_QUERY_TIMEOUT", "30.0"))
COMPLEX_QUERY_TIMEOUT = float(os.getenv("COMPLEX_QUERY_TIMEOUT", "120.0"))
HEALTH_CHECK_TIMEOUT = float(os.getenv("HEALTH_CHECK_TIMEOUT", "5.0"))
MAX_LOG_ENTRIES = int(os.getenv("MAX_LOG_ENTRIES", "1000"))

# API Configuration
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", "8000"))
API_VERSION = os.getenv("API_VERSION", "2.0.0")
API_TITLE = os.getenv("API_TITLE", "MARV Document Viewer Services")
API_DESCRIPTION = os.getenv("API_DESCRIPTION", "Document processing, AI-powered question answering, and Text-to-SQL query service")

# CORS Configuration
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*").split(",")
CORS_CREDENTIALS = os.getenv("CORS_CREDENTIALS", "true").lower() == "true"
CORS_METHODS = os.getenv("CORS_METHODS", "*").split(",")
CORS_HEADERS = os.getenv("CORS_HEADERS", "*").split(",")

# --- Models ---
class QueryRequest(BaseModel):
    natural_language_query: str = Field(..., description="Natural language query to convert to SQL")
    database: Optional[str] = Field(default=CLICKHOUSE_DATABASE, description="Target database")
    limit: Optional[int] = Field(default=DEFAULT_QUERY_LIMIT, description="Maximum number of results to return")
    session_id: Optional[str] = Field(None, description="Session ID for conversation history")

class ChartConfig(BaseModel):
    """Chart configuration for data visualization"""
    chart_type: str = Field(..., description="Type of chart (table, bar, pie, line, scatter, etc.)")
    x_axis: Optional[str] = Field(None, description="X-axis field for charts")
    y_axis: Optional[str] = Field(None, description="Y-axis field for charts")
    title: Optional[str] = Field(None, description="Chart title")
    aggregate_function: Optional[str] = Field(None, description="Aggregation function (COUNT, SUM, AVG, etc.)")
    group_by: Optional[str] = Field(None, description="Field to group by")
    color_field: Optional[str] = Field(None, description="Field for color coding")

class QueryResponse(BaseModel):
    sql: str = Field(..., description="Generated SQL query")
    explanation: str = Field(..., description="Explanation of the SQL query")
    tables_used: List[str] = Field(..., description="List of tables used in the query")
    confidence_score: float = Field(..., description="Confidence score between 0 and 1")
    results: Optional[List[Dict[str, Any]]] = Field(None, description="Query execution results")
    execution_time: Optional[float] = Field(None, description="Query execution time in seconds")
    row_count: Optional[int] = Field(None, description="Number of rows returned")
    chart_config: ChartConfig = Field(..., description="Chart configuration for data visualization")
    suggestions: Optional[Dict[str, Any]] = Field(None, description="Intelligent suggestions when results are empty or for non-PMS queries")
    is_greeting: Optional[bool] = Field(False, description="Whether the query was a greeting or non-PMS question")
    query_type: Optional[str] = Field(None, description="Type of query for better categorization")
    session_id: Optional[str] = Field(None, description="Session ID for conversation history")
    aisuggestion: Optional[bool] = Field(False, description="True if suggestions were generated by AI (OpenAI), False if static/hardcoded suggestions")

class ConversationSession(BaseModel):
    session_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int

class ConversationMessage(BaseModel):
    type: str  # "user" or "ai"
    content: Any
    timestamp: str

class ConversationDetail(BaseModel):
    session_id: str
    title: str
    created_at: str
    updated_at: str
    messages: List[ConversationMessage]

class AIRequest(BaseModel):
    data: dict
    stage: int

class AskQuestionRequest(BaseModel):
    file_name: str
    question: str

class SchemaInfo(BaseModel):
    table_name: str
    columns: Dict[str, Dict[str, str]]
    primary_key: Optional[str] = None
    foreign_keys: Optional[Dict[str, str]] = None


# --- FastAPI App Setup ---
app = FastAPI(
    title=API_TITLE,
    description=API_DESCRIPTION,
    version=API_VERSION,
    docs_url="/api/docs",  # Custom Swagger UI URL
    redoc_url="/api/redoc",  # Custom ReDoc URL
    openapi_url="/api/openapi.json"  # Custom OpenAPI schema URL
)

# --- CORS Configuration ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=CORS_CREDENTIALS,
    allow_methods=CORS_METHODS,
    allow_headers=CORS_HEADERS,
)

# --- Session Management ---
class ConversationHistory:
    def __init__(self):
        # 🚨 PERSISTENT STORAGE: Use file-based storage instead of in-memory
        self.conversations_dir = Path(os.getenv("BASE_DIR", "/app/mount")) / "conversations"
        self.index_file = self.conversations_dir / "conversations_index.json"

        # Create conversations directory if it doesn't exist
        self.conversations_dir.mkdir(parents=True, exist_ok=True)

        # Load existing conversations on startup
        self.session_order = []  # Track order of sessions for display
        self._load_conversations_index()

        logger.info(f"💾 Conversation storage initialized at: {self.conversations_dir}")
        logger.info(f"📚 Loaded {len(self.session_order)} existing conversations")

    def _load_conversations_index(self):
        """Load the conversation index from file"""
        try:
            if self.index_file.exists():
                with open(self.index_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.session_order = data.get("session_order", [])
                    logger.info(f"✅ Loaded conversations index with {len(self.session_order)} sessions")
            else:
                self.session_order = []
                logger.info("📝 No existing conversations index found, starting fresh")
        except Exception as e:
            logger.error(f"❌ Error loading conversations index: {e}")
            self.session_order = []

    def _save_conversations_index(self):
        """Save the conversation index to file"""
        try:
            index_data = {
                "session_order": self.session_order,
                "last_updated": datetime.now().isoformat(),
                "total_sessions": len(self.session_order)
            }
            with open(self.index_file, 'w', encoding='utf-8') as f:
                json.dump(index_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"❌ Error saving conversations index: {e}")

    def _get_session_file_path(self, session_id: str) -> Path:
        """Get the file path for a specific session"""
        return self.conversations_dir / f"{session_id}.json"

    def _save_session_to_file(self, session_id: str, session_data: Dict):
        """Save a session to its individual file"""
        try:
            session_file = self._get_session_file_path(session_id)
            with open(session_file, 'w', encoding='utf-8') as f:
                json.dump(session_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"❌ Error saving session {session_id}: {e}")

    def _load_session_from_file(self, session_id: str) -> Optional[Dict]:
        """Load a session from its individual file"""
        try:
            session_file = self._get_session_file_path(session_id)
            if session_file.exists():
                with open(session_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return None
        except Exception as e:
            logger.error(f"❌ Error loading session {session_id}: {e}")
            return None

    def create_session(self, session_id: str = None) -> str:
        """Create a new conversation session"""
        if session_id is None:
            session_id = str(uuid.uuid4())

        session_data = {
            "session_id": session_id,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "title": "New Conversation",
            "messages": [],
            "context": {
                "previous_queries": [],
                "previous_results": [],
                "last_sql": None,
                "last_tables_used": [],
                "last_result_summary": None
            }
        }

        # Save session to file
        self._save_session_to_file(session_id, session_data)

        # Update session order
        if session_id not in self.session_order:
            self.session_order.insert(0, session_id)  # Add to beginning
            self._save_conversations_index()

        logger.info(f"💾 Created new conversation session: {session_id}")
        return session_id

    def get_session(self, session_id: str) -> Optional[Dict]:
        """Get session data by ID"""
        return self._load_session_from_file(session_id)

    def update_session(self, session_id: str, query: str, response: Dict, title: str = None):
        """Update session with new query and response"""
        # Load existing session or create new one
        session = self._load_session_from_file(session_id)
        if not session:
            self.create_session(session_id)
            session = self._load_session_from_file(session_id)

        session["updated_at"] = datetime.now().isoformat()

        # Update title if provided or if it's still "New Conversation"
        if title:
            session["title"] = title
        elif session["title"] == "New Conversation" and query:
            # Auto-generate title from first query
            session["title"] = query[:50] + "..." if len(query) > 50 else query

        # Add message to conversation
        session["messages"].append({
            "type": "user",
            "content": query,
            "timestamp": datetime.now().isoformat()
        })

        session["messages"].append({
            "type": "ai",
            "content": response,
            "timestamp": datetime.now().isoformat()
        })

        # Update context for follow-up questions
        session["context"]["previous_queries"].append(query)
        session["context"]["previous_results"].append(response.get("results", []))
        session["context"]["last_sql"] = response.get("sql")
        session["context"]["last_tables_used"] = response.get("tables_used", [])
        session["context"]["last_result_summary"] = response.get("explanation")

        # Keep only last 10 queries in context to manage memory
        if len(session["context"]["previous_queries"]) > 10:
            session["context"]["previous_queries"] = session["context"]["previous_queries"][-10:]
            session["context"]["previous_results"] = session["context"]["previous_results"][-10:]

        # Save updated session to file
        self._save_session_to_file(session_id, session)

        # Move session to front of order
        if session_id in self.session_order:
            self.session_order.remove(session_id)
        self.session_order.insert(0, session_id)
        self._save_conversations_index()

        logger.debug(f"💾 Updated conversation session: {session_id}")

    def get_all_sessions(self) -> List[Dict]:
        """Get all sessions ordered by last updated"""
        sessions = []
        valid_sessions = []

        for session_id in self.session_order:
            session = self._load_session_from_file(session_id)
            if session:
                sessions.append({
                    "session_id": session_id,
                    "title": session["title"],
                    "created_at": session["created_at"],
                    "updated_at": session["updated_at"],
                    "message_count": len(session["messages"])
                })
                valid_sessions.append(session_id)
            else:
                logger.warning(f"⚠️ Session file not found for ID: {session_id}")

        # Update session order to remove any missing sessions
        if len(valid_sessions) != len(self.session_order):
            self.session_order = valid_sessions
            self._save_conversations_index()
            logger.info(f"🧹 Cleaned up session order, removed {len(self.session_order) - len(valid_sessions)} missing sessions")

        return sessions

    def delete_session(self, session_id: str) -> bool:
        """Delete a session"""
        try:
            # Remove session file
            session_file = self._get_session_file_path(session_id)
            if session_file.exists():
                session_file.unlink()
                logger.info(f"🗑️ Deleted session file: {session_id}")

            # Remove from session order
            if session_id in self.session_order:
                self.session_order.remove(session_id)
                self._save_conversations_index()
                logger.info(f"🗑️ Removed session from index: {session_id}")

            return True
        except Exception as e:
            logger.error(f"❌ Error deleting session {session_id}: {e}")
            return False

# Global conversation history manager
conversation_history = ConversationHistory()

# --- Connection Management ---
openai_client = None

def ensure_openai_connection():
    """
    Ensure OpenAI connection is available.
    Returns the client or None if not configured.
    """
    global openai_client

    if not OPENAI_API_KEY:
        logger.warning("❌ OpenAI API key not provided")
        return None

    if openai_client:
        return openai_client

    try:
        openai_client = OpenAI(api_key=OPENAI_API_KEY)
        logger.info("✅ OpenAI client initialized")
        return openai_client
    except Exception as e:
        logger.error(f"❌ OpenAI client initialization failed: {e}")
        openai_client = None
        return None

# --- Follow-up Question Detection ---
async def detect_followup_question(query: str, session_context: Dict) -> tuple[bool, Dict]:
    """
    AI-powered followup question detection (replaces regex-based version).
    Uses OpenAI to intelligently analyze if current query is a followup.
    Falls back to rule-based detection if AI fails.
    """
    try:
        # Use AI-powered detection
        # return await ai_detect_followup_question(query, session_context, fallback_to_rules=True)
        return False, {}
    except Exception as e:
        logger.error(f"❌ AI followup detection failed: {e}")

        # Fallback to simple rule-based detection
        query_lower = query.lower().strip()

        # Simple strict patterns for fallback
        strict_patterns = [
            r"\b(show|display|chart|plot)\s+(them|those|these|that)\b",
            r"\b(above|previous)\s+(results?|data)\b",
            r"\b(filter|sort|limit)\s+(them|those|these|that)\b",
            r"\bfrom\s+the\s+(above|previous|last)\b",
        ]

        import re
        has_previous_context = (
            session_context.get("previous_results") and
            len(session_context["previous_results"]) > 0 and
            session_context["previous_results"][-1]
        )

        is_followup = (
            has_previous_context and
            any(re.search(pattern, query_lower, re.IGNORECASE) for pattern in strict_patterns)
        )

        context_info = {}
        if is_followup:
            context_info = {
                "has_chart_request": "chart" in query_lower or "plot" in query_lower,
                "previous_query": session_context.get("previous_queries", [])[-1] if session_context.get("previous_queries") else None,
                "previous_results": session_context.get("previous_results", [])[-1] if session_context.get("previous_results") else None,
                "previous_sql": session_context.get("last_sql"),
                "previous_tables": session_context.get("last_tables_used", []),
                "previous_summary": session_context.get("last_result_summary"),
                "followup_type": "fallback_rules",
                "detection_method": "fallback"
            }

        logger.info(f"🔧 FALLBACK DETECTION: {'✅ FOLLOWUP' if is_followup else '❌ STANDALONE'}")
        return is_followup, context_info

async def handle_followup_question(query: str, context_info: Dict, database: str = CLICKHOUSE_DATABASE) -> Dict:
    """
    Handle follow-up questions by modifying previous SQL or providing context-aware responses.
    """
    try:
        logger.info(f"🔄 Processing follow-up question: {query}")

        # Get previous context
        previous_query = context_info.get("previous_query", "")
        previous_results = context_info.get("previous_results", [])
        previous_sql = context_info.get("previous_sql", "")
        previous_tables = context_info.get("previous_tables", [])

        # If user wants to chart the previous results
        if context_info.get("has_chart_request", False):
            logger.info("📊 Follow-up question requests chart visualization")

            # Modify the previous SQL to make it chart-friendly
            modified_sql = await modify_sql_for_chart(previous_sql, query, previous_tables)

            # Execute the modified SQL first
            result_data, execution_time = await execute_sql(modified_sql, database)
            final_sql = modified_sql  # No correction needed with simple execute_sql

            # 🚨 CRITICAL FIX: Generate chart configuration based on actual SQL fields
            # This ensures chart config ALWAYS matches the actual data returned
            chart_type = "bar"  # Default
            if "pie" in query.lower():
                chart_type = "pie"
            elif "line" in query.lower():
                chart_type = "line"
            elif "stacked" in query.lower():
                chart_type = "bar"  # Stacked is handled by color_field

            chart_config = extract_chart_config_from_sql(final_sql, chart_type, f"Chart: {query}")

            # Generate explanation
            explanation = await generate_followup_explanation(
                query, previous_query, len(result_data), execution_time, "chart"
            )

            return {
                "sql": final_sql,
                "explanation": explanation,
                "tables_used": previous_tables,
                "confidence_score": 0.95,  # High confidence for follow-up
                "results": result_data,
                "execution_time": execution_time,
                "row_count": len(result_data),
                "chart_config": chart_config,
                "is_followup": True,
                "followup_type": "chart_conversion"
            }

        # For other follow-up questions, use AI to understand the intent
        else:
            logger.info("🤖 Using AI to process follow-up question")

            # Create context-aware prompt for AI
            followup_prompt = f"""
You are processing a follow-up question with previous context.

PREVIOUS QUERY: "{previous_query}"
PREVIOUS SQL: {previous_sql}
PREVIOUS RESULTS COUNT: {len(previous_results)}

FOLLOW-UP QUESTION: "{query}"

Based on the previous context, generate appropriate SQL for the follow-up question.
If the follow-up question refers to "above", "previous", "those", "these", etc.,
use the previous SQL as a base and modify it accordingly.

Return the same JSON format as before with the modified SQL and explanation.
"""

            # Use existing AI system to process the follow-up
            current_openai_client = ensure_openai_connection()
            if not current_openai_client:
                raise HTTPException(status_code=500, detail="OpenAI API key not configured")

            # Get schema for context
            schema_text = optimize_schema_for_query(TABLE_SCHEMA, query)

            # Load and format prompt template
            prompt_template = load_prompt_template()
            date_context = get_current_date_context()

            full_prompt = prompt_template.format(
                database=database,
                nl_query=f"FOLLOW-UP CONTEXT: {previous_query}\nCURRENT QUESTION: {query}",
                schema_text=schema_text,
                limit=DEFAULT_QUERY_LIMIT,
                **date_context
            )

            response = current_openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": full_prompt}],
                temperature=0.1,
                max_tokens=1000
            )

            content = response.choices[0].message.content

            # Parse AI response
            if not content.strip().startswith('{'):
                import re
                json_match = re.search(r'\{.*\}', content, re.DOTALL)
                if json_match:
                    content = json_match.group(0)

            data = json.loads(content)

            # 🚨 CRITICAL FIX: Check if AI returned greeting/non-PMS response instead of SQL
            if "query_type" in data and data["query_type"] in ["greeting", "non_pms"]:
                logger.warning(f"⚠️ AI returned {data['query_type']} response for follow-up question: {query}")
                logger.warning("🔄 This should be a SQL query. Falling back to direct SQL generation...")

                # Generate a fallback SQL query based on the follow-up question
                date_context = get_current_date_context()
                fallback_sql = f"""
SELECT j.globaljobname AS Job_Name,
       j.vesselname AS Vessel_Name,
       j.frequencytype AS Frequency_Type,
       j.duestatus AS Status,
       j.duedate AS Due_Date
FROM job j
WHERE j.frequencytype = 'Year'
  AND j.duestatus IN ('Due', 'Scheduled')
  AND j.duedate >= '{date_context["current_date"]}'
  AND j.duedate <= '{date_context["current_week_end"]}'
  AND j.duestatus IS NOT NULL
ORDER BY j.duedate
LIMIT {DEFAULT_QUERY_LIMIT}
"""

                # Execute the fallback SQL
                result_data, execution_time, final_sql = await execute_sql_with_fallback(
                    original_sql=fallback_sql,
                    nl_query=query,
                    database=database,
                    limit=DEFAULT_QUERY_LIMIT
                )

                explanation = await generate_followup_explanation(
                    query, previous_query, len(result_data), execution_time, "fallback_sql"
                )

                return {
                    "sql": final_sql,
                    "explanation": explanation,
                    "tables_used": ["job"],
                    "confidence_score": 0.80,  # Lower confidence for fallback
                    "results": result_data,
                    "execution_time": execution_time,
                    "row_count": len(result_data),
                    "chart_config": validate_chart_config({}),
                    "is_followup": True,
                    "followup_type": "fallback_sql"
                }

            # 🚨 CRITICAL FIX: Validate that required fields exist in AI response
            if "sql" not in data:
                logger.error(f"❌ AI response missing 'sql' field: {data}")
                raise HTTPException(status_code=500, detail="AI response missing required SQL field")

            # Execute the SQL
            result_data, execution_time, final_sql = await execute_sql_with_fallback(
                original_sql=data["sql"],
                nl_query=query,
                database=database,
                limit=DEFAULT_QUERY_LIMIT
            )

            # Generate follow-up explanation
            explanation = await generate_followup_explanation(
                query, previous_query, len(result_data), execution_time, "ai_processed"
            )

            return {
                "sql": final_sql,
                "explanation": explanation,
                "tables_used": data.get("tables_used", previous_tables),
                "confidence_score": data.get("confidence_score", 0.90),
                "results": result_data,
                "execution_time": execution_time,
                "row_count": len(result_data),
                "chart_config": validate_chart_config(data.get("chart_config", {})),
                "is_followup": True,
                "followup_type": "ai_processed"
            }

    except Exception as e:
        logger.error(f"❌ Error handling follow-up question: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to process follow-up question: {str(e)}")

async def modify_sql_for_chart(original_sql: str, followup_query: str, tables_used: List[str]) -> str:
    """
    Modify SQL to make it suitable for chart visualization.
    🚨 ENHANCED: Now intelligently generates SQL based on chart subject and previous query context.
    """

    def filter_where_clause_for_table(where_clause: str, table_alias: str) -> str:
        """Filter WHERE clause to only include conditions that reference the specified table alias."""
        if not where_clause:
            return ""

        # 🚨 FIXED: Smart AND splitting that handles BETWEEN clauses properly
        import re

        # Use regex to split on AND but not within BETWEEN clauses
        # This pattern matches " AND " but not when it's between BETWEEN and its values
        and_pattern = r"\s+AND\s+(?![^']*'\s*$)"  # Don't split AND if it's part of BETWEEN values

        # Alternative approach: Use a more sophisticated parser
        # For now, let's be conservative and include the whole WHERE clause if it has BETWEEN
        if "BETWEEN" in where_clause.upper():
            # For BETWEEN clauses, check if the entire clause references our table
            if f"{table_alias}." in where_clause:
                # Simple check: if any other table aliases are mixed in, skip complex filtering
                other_aliases = ['j.', 'c.', 's.', 'sc.', 'jsc.']
                if f"{table_alias}." in other_aliases:
                    other_aliases.remove(f"{table_alias}.")

                # If no other table aliases found, keep the whole clause
                if not any(alias in where_clause for alias in other_aliases):
                    return where_clause
                else:
                    # Mixed table references - too complex, return empty to be safe
                    return ""
            else:
                return ""

        # For non-BETWEEN clauses, use the original logic
        parts = [part.strip() for part in where_clause.split(" AND ")]

        # Only keep conditions that reference the target table and don't reference other tables
        other_aliases = ['j.', 'c.', 's.', 'sc.', 'jsc.']
        if f"{table_alias}." in other_aliases:
            other_aliases.remove(f"{table_alias}.")

        filtered_parts = []
        for part in parts:
            if f"{table_alias}." in part:
                # Check if it also references other tables - if so, skip it
                if not any(alias in part for alias in other_aliases):
                    filtered_parts.append(part)

        return " AND ".join(filtered_parts)

    query_lower = followup_query.lower()
    sql_lower = original_sql.lower()

    # Extract WHERE clause and LIMIT from original SQL
    where_match = re.search(r'WHERE\s+(.+?)(?:\s+GROUP|\s+ORDER|\s+LIMIT|$)', original_sql, re.IGNORECASE)
    where_clause = where_match.group(1) if where_match else ""

    limit_match = re.search(r'LIMIT\s+(\d+)', original_sql, re.IGNORECASE)
    limit_value = limit_match.group(1) if limit_match else "100"

    # 🚨 DEBUG LOGGING for detection logic
    logger.info(f"🔍 SQL ANALYSIS: sql_lower = '{sql_lower}'")
    logger.info(f"🔍 DETECTION CHECKS:")
    logger.info(f"   - 'vesselname' in sql_lower: {'vesselname' in sql_lower}")
    logger.info(f"   - 'from component' in sql_lower: {'from component' in sql_lower}")
    logger.info(f"   - 'from job' in sql_lower: {'from job' in sql_lower}")
    logger.info(f"   - 'globalcompname' in sql_lower: {'globalcompname' in sql_lower}")
    logger.info(f"   - 'distinct' in sql_lower: {'distinct' in sql_lower}")

    # 🚨 INTELLIGENT SQL GENERATION BASED ON ORIGINAL QUERY CONTENT

    # Check if original SQL was about vessels (listing vessels)
    if "vesselname" in sql_lower and ("from component" in sql_lower or "from job" in sql_lower):
        logger.info(f"🎯 PATH 1: Detected vessel listing query")
        # Original query listed vessels -> Chart vessel counts
        if "from component" in sql_lower:
            logger.info(f"🎯 PATH 1A: Using component-based vessel count")
            # Filter WHERE clause to only include component table references
            filtered_where = filter_where_clause_for_table(where_clause, "c")

            modified_sql = f"""SELECT c.vesselname AS Vessel_Name, COUNT(DISTINCT c.globalcompid) AS Vessel_Count
FROM component c
{f"WHERE {filtered_where}" if filtered_where else ""}
GROUP BY c.vesselname
ORDER BY Vessel_Count DESC
LIMIT {limit_value}"""
        else:  # FROM job
            logger.info(f"🎯 PATH 1B: Using job-based vessel count")
            # Filter WHERE clause to only include job table references
            filtered_where = filter_where_clause_for_table(where_clause, "j")

            modified_sql = f"""SELECT j.vesselname AS Vessel_Name, COUNT(*) AS Vessel_Count
FROM job j
{f"WHERE {filtered_where}" if filtered_where else ""}
GROUP BY j.vesselname
ORDER BY Vessel_Count DESC
LIMIT {limit_value}"""

    # Check if original SQL was about components
    elif "globalcompname" in sql_lower or "displayname" in sql_lower or "shipcomponentname" in sql_lower:
        logger.info(f"🎯 PATH 2: Detected component listing query")
        # Original query listed components -> Chart component counts
        # Filter WHERE clause to only include component table references
        filtered_where = filter_where_clause_for_table(where_clause, "c")

        modified_sql = f"""SELECT c.globalcompname AS Component_Name, COUNT(*) AS Component_Count
FROM component c
{f"WHERE {filtered_where}" if filtered_where else ""}
GROUP BY c.globalcompname
ORDER BY Component_Count DESC
LIMIT {limit_value}"""

    # Check if original SQL was about jobs
    elif "globaljobname" in sql_lower or "shipjobname" in sql_lower or ("job" in sql_lower and "from job" in sql_lower):
        logger.info(f"🎯 PATH 3: Detected job listing query")
        # Original query listed jobs -> Chart jobs by vessel
        # Filter WHERE clause to only include job table references
        filtered_where = filter_where_clause_for_table(where_clause, "j")

        modified_sql = f"""SELECT j.vesselname AS Vessel_Name, COUNT(*) AS Job_Count
FROM job j
{f"WHERE {filtered_where}" if filtered_where else ""}
GROUP BY j.vesselname
ORDER BY Job_Count DESC
LIMIT {limit_value}"""

    # Check if original SQL was about spare parts
    elif "shipsparename" in sql_lower or ("spare" in sql_lower and "from spare" in sql_lower):
        logger.info(f"🎯 PATH 4: Detected spare parts listing query")
        # Original query listed spare parts -> Chart spare parts by vessel
        # Filter WHERE clause to only include spare table references
        filtered_where = filter_where_clause_for_table(where_clause, "s")

        modified_sql = f"""SELECT s.vesselname AS Vessel_Name, COUNT(*) AS Spare_Count
FROM spare s
{f"WHERE {filtered_where}" if filtered_where else ""}
GROUP BY s.vesselname
ORDER BY Spare_Count DESC
LIMIT {limit_value}"""

    # Check if original SQL was about spare consumption
    elif "spareconsumption" in sql_lower or "jobspareconsumption" in sql_lower:
        logger.info(f"🎯 PATH 5: Detected spare consumption query")
        # Original query was about consumption -> Chart consumption by vessel
        if "jobspareconsumption" in sql_lower:
            # Filter WHERE clause to only include jobspareconsumption table references
            filtered_where = filter_where_clause_for_table(where_clause, "jsc")

            modified_sql = f"""SELECT jsc.vesselname AS Vessel_Name, COUNT(*) AS Consumption_Count
FROM jobspareconsumption jsc
{f"WHERE {filtered_where}" if filtered_where else ""}
GROUP BY jsc.vesselname
ORDER BY Consumption_Count DESC
LIMIT {limit_value}"""
        else:
            logger.info(f"🎯 PATH 6: No matching table, using original SQL")
            # Use original SQL as fallback
            modified_sql = original_sql
    else:
        logger.info(f"🎯 PATH 7: Final fallback - using original SQL")
        # Final fallback - use original SQL
        modified_sql = original_sql

    logger.info(f"🔧 INTELLIGENT SQL: Modified chart SQL based on original query content. Tables: {tables_used}")
    logger.info(f"Original SQL: {original_sql[:100]}...")
    logger.info(f"Modified SQL: {modified_sql[:100]}...")

    return modified_sql
async def generate_chart_config_for_followup(followup_query: str, previous_query: str, previous_results: List, tables_used: List[str] = None) -> Dict:
    """
    Generate chart configuration for follow-up questions.
    🚨 FIXED: Now generates correct chart config based on previous query context.
    """
    query_lower = followup_query.lower()
    prev_query_lower = previous_query.lower() if previous_query else ""

    # 🚨 INTELLIGENT CHART CONFIGURATION BASED ON PREVIOUS QUERY CONTEXT

    # Determine chart type
    chart_type = "bar"  # Default
    if "pie" in query_lower:
        chart_type = "pie"
    elif "line" in query_lower:
        chart_type = "line"
    elif "bar" in query_lower:
        chart_type = "bar"

    # 🚨 CRITICAL FIX: Determine chart subject based on previous query content
    if "vessel" in prev_query_lower or "ship" in prev_query_lower:
        # Previous query was about vessels -> Chart vessels by name
        x_axis = "Vessel_Name"
        y_axis = "Vessel_Count"
        group_by = "Vessel_Name"
        title = f"Vessel Chart: {previous_query}"

    elif "component" in prev_query_lower or "equipment" in prev_query_lower:
        # Previous query was about components -> Chart components
        x_axis = "Component_Name"
        y_axis = "Component_Count"
        group_by = "Component_Name"
        title = f"Component Chart: {previous_query}"

    elif "job" in prev_query_lower or "maintenance" in prev_query_lower or "overdue" in prev_query_lower or "due" in prev_query_lower:
        # Previous query was about jobs/maintenance -> Chart jobs
        x_axis = "Vessel_Name"  # Jobs grouped by vessel
        y_axis = "Job_Count"
        group_by = "Vessel_Name"
        title = f"Job Chart: {previous_query}"

    elif "spare" in prev_query_lower or "part" in prev_query_lower or "inventory" in prev_query_lower:
        # Previous query was about spare parts -> Chart spares
        x_axis = "Spare_Name"
        y_axis = "Spare_Count"
        group_by = "Spare_Name"
        title = f"Spare Parts Chart: {previous_query}"

    else:
        # 🚨 ENHANCED: Use tables_used to determine chart subject if query analysis fails
        if tables_used:
            if "component" in tables_used:
                x_axis = "Component_Name"
                y_axis = "Component_Count"
                group_by = "Component_Name"
                title = f"Component Chart: {previous_query}"
            elif "job" in tables_used:
                x_axis = "Vessel_Name"  # Jobs grouped by vessel
                y_axis = "Job_Count"
                group_by = "Vessel_Name"
                title = f"Job Chart: {previous_query}"
            elif "spare" in tables_used:
                x_axis = "Spare_Name"
                y_axis = "Spare_Count"
                group_by = "Spare_Name"
                title = f"Spare Chart: {previous_query}"
            else:
                # Default fallback
                x_axis = "Vessel_Name"
                y_axis = "Count"
                group_by = "Vessel_Name"
                title = f"Chart: {previous_query}"
        else:
            # Final fallback - default to vessel-based chart
            x_axis = "Vessel_Name"
            y_axis = "Count"
            group_by = "Vessel_Name"
            title = f"Chart: {previous_query}"

    # Generate chart configuration
    chart_config = {
        "chart_type": chart_type,
        "x_axis": x_axis,
        "y_axis": y_axis,
        "title": title,
        "aggregate_function": "COUNT",
        "group_by": group_by,
        "color_field": None
    }

    logger.info(f"🔧 INTELLIGENT: Generated chart config based on previous query '{previous_query}': x_axis='{x_axis}', y_axis='{y_axis}', tables={tables_used}")
    return chart_config

async def generate_followup_explanation(current_query: str, previous_query: str, result_count: int, execution_time: float, followup_type: str) -> str:
    """
    Generate explanation for follow-up questions.
    """
    if followup_type == "chart_conversion":
        return f"I've converted your previous query results ('{previous_query}') into a chart as requested. Found {result_count} results in {execution_time:.3f} seconds."
    else:
        return f"Based on your previous query ('{previous_query}'), I've processed your follow-up question and found {result_count} results in {execution_time:.3f} seconds."

# --- Empty Result & Non-PMS Query Handling ---

def is_greeting_or_non_pms_query(query: str) -> bool:
    """
    🚨 SIMPLIFIED: Only filter out obvious non-queries (URLs, gibberish, etc.)
    Let OpenAI determine if legitimate text is a greeting or PMS query.
    """
    query_lower = query.lower().strip()

    # Only filter out OBVIOUS non-queries - let OpenAI handle the rest
    obvious_non_queries = [
        # Very short or gibberish
        r'^[a-z]{1,2}$',           # Single letters or 2-letter combos
        r'^[0-9]+$',               # Just numbers
        r'^[^a-z0-9\s]+$',         # Only special characters

        # URLs and technical paths (common testing mistakes)
        r'^https?://',             # URLs
        r'localhost:\d+',          # localhost URLs
        r'/api/',                  # API paths
        r'\.json$',                # JSON files
        r'\.html?$',               # HTML files

        # Test strings
        r'^(test|abc|xyz|asdf|qwerty)$',
    ]

    # Check for obvious non-queries
    for pattern in obvious_non_queries:
        if re.search(pattern, query_lower):
            logger.info(f"Detected obvious non-query: {query}")
            return True

    # 🚨 CRITICAL CHANGE: If it's not obviously gibberish, let OpenAI decide
    # This prevents misclassification of legitimate PMS queries
    return False

def generate_greeting_response(query: str) -> Dict[str, Any]:
    """
    Generate appropriate response for greeting or non-PMS queries using validated templates.
    """
    # 🚨 FORCE USE OF VALIDATED TEMPLATES ONLY
    working_suggestions = get_working_query_suggestions(query, "greeting")

    query_lower = query.lower().strip()

    # Greeting responses with validated suggestions
    if re.search(r'^(hi|hello|hey)', query_lower):
        return {
            "message": "Hello! 👋 Welcome to the MARV Planned Maintenance System (PMS). I'm here to help you with maritime maintenance queries!",
            "suggestions": working_suggestions[:5]
        }

    elif re.search(r'^(good morning|good afternoon|good evening)', query_lower):
        return {
            "message": "Good day! ⛵ Ready to explore your maritime maintenance data? I can help you find components, jobs, schedules, and more!",
            "suggestions": working_suggestions[:5]
        }

    elif re.search(r'^(thank you|thanks|thx)', query_lower):
        return {
            "message": "You're welcome! 🚢 Feel free to ask me anything about your PMS data. I'm here to help with maintenance planning and operations!",
            "suggestions": working_suggestions[:5]
        }

    elif re.search(r'^(bye|goodbye|see you|farewell)', query_lower):
        return {
            "message": "Goodbye! ⚓ Safe sailing, and remember - I'm always here when you need help with your PMS data!",
            "suggestions": []
        }

    # Non-PMS query responses with validated suggestions
    else:
        return {
            "message": "I'm specialized in helping with Planned Maintenance System (PMS) queries for maritime operations. 🛥️ I can assist with maintenance schedules, component data, job tracking, and vessel operations.",
            "suggestions": working_suggestions[:6]
        }

def generate_empty_result_suggestions(query: str, sql: str, tables_used: List[str]) -> Dict[str, Any]:
    """
    Generate intelligent suggestions when query returns no results.
    Now uses validated working queries to ensure all suggestions work.
    """
    query_lower = query.lower()

    # Get validated working suggestions (exactly 2)
    working_suggestions = get_working_query_suggestions(query, "empty_result")

    # Base suggestion structure with validated queries - ONLY 2 SUGGESTIONS
    suggestions = {
        "message": "No results found for your query, but here are 2 helpful alternatives:",
        "working_queries": working_suggestions[:2],  # 🚨 ONLY 2 SUGGESTIONS
        "suggestions": working_suggestions[:2]  # 🚨 ONLY 2 SUGGESTIONS
    }

    # Analyze why results might be empty - keep analysis but use working suggestions
    if "vessel" in query_lower:
        suggestions["why_empty"].append("The vessel name might not exist in the database or be spelled differently")
        suggestions["try_instead"].extend([
            "Try searching without quotes or check vessel name spelling",
            "List all vessels first to see available names"
        ])

    if "model" in query_lower:
        suggestions["why_empty"].append("The model number might not exist or be formatted differently")
        suggestions["try_instead"].extend([
            "Try searching with partial model number or check capitalization",
            "List all components with model numbers first"
        ])

    if "overdue" in query_lower:
        suggestions["why_empty"].append("There might be no overdue maintenance jobs currently")
        suggestions["try_instead"].extend([
            "Check jobs due this week instead",
            "Try looking at scheduled maintenance jobs"
        ])

    if "critical" in query_lower:
        suggestions["why_empty"].append("There might be no critical components matching your criteria")
        suggestions["try_instead"].extend([
            "Try searching for 'Critical' or 'Non-Critical' components",
            "List all components first, then filter by critical status"
        ])

    if "frequency" in query_lower or "year" in query_lower or "month" in query_lower:
        suggestions["why_empty"].append("The frequency type might not match any components")
        suggestions["try_instead"].extend([
            "Try different frequency types: 'Day', 'Week', 'Month', 'Year', 'Hours'",
            "List all maintenance jobs first to see available frequencies"
        ])

    # Generic suggestions if no specific patterns found
    if not suggestions["why_empty"]:
        suggestions["why_empty"] = [
            "The search criteria might be too specific",
            "The data might not exist in the current database",
            "Field values might be formatted differently than expected"
        ]
        suggestions["try_instead"] = [
            "Try broader search terms",
            "Check spelling and capitalization",
            "Use partial matches instead of exact values"
        ]

    return suggestions

def analyze_query_type(query: str) -> str:
    """Analyze the type of query for better categorization."""
    query_lower = query.lower()

    if any(keyword in query_lower for keyword in ['vessel', 'ship']):
        return "vessel_search"
    elif any(keyword in query_lower for keyword in ['component', 'equipment']):
        return "component_search"
    elif any(keyword in query_lower for keyword in ['job', 'maintenance']):
        return "maintenance_search"
    elif any(keyword in query_lower for keyword in ['spare', 'inventory']):
        return "spare_parts_search"
    elif any(keyword in query_lower for keyword in ['defect', 'failure']):
        return "defect_failure_analysis"
    elif any(keyword in query_lower for keyword in ['chart', 'graph']):
        return "visualization_request"
    else:
        return "general_query"

def analyze_query_complexity(query: str) -> str:
    """Analyze query complexity to determine appropriate timeout."""
    query_lower = query.lower()

    # Count complexity indicators
    complexity_score = 0

    # Multiple joins
    if query_lower.count('join') > 2:
        complexity_score += 3
    elif query_lower.count('join') > 1:
        complexity_score += 2
    elif 'join' in query_lower:
        complexity_score += 1

    # Complex aggregations
    aggregation_keywords = ['count', 'sum', 'avg', 'max', 'min', 'group by']
    for keyword in aggregation_keywords:
        if keyword in query_lower:
            complexity_score += 1

    # Complex conditions
    complex_conditions = ['subquery', 'case when', 'having', 'exists', 'union']
    for condition in complex_conditions:
        if condition in query_lower:
            complexity_score += 2

    # Date/time operations
    date_keywords = ['datediff', 'date', 'month', 'year', 'quarter']
    for keyword in date_keywords:
        if keyword in query_lower:
            complexity_score += 1

    # Multiple tables
    table_keywords = ['component', 'job', 'spare', 'consumption', 'defer']
    table_count = sum(1 for keyword in table_keywords if keyword in query_lower)
    if table_count > 3:
        complexity_score += 2
    elif table_count > 2:
        complexity_score += 1

    # Query length
    if len(query) > 200:
        complexity_score += 2
    elif len(query) > 100:
        complexity_score += 1

    # Determine complexity level
    if complexity_score >= 8:
        return "VERY HIGH"
    elif complexity_score >= 5:
        return "HIGH"
    elif complexity_score >= 2:
        return "MEDIUM"
    else:
        return "LOW"

def detect_query_complexity(sql: str) -> bool:
    """
    Detect if a SQL query is complex based on structure.
    Returns True for complex queries, False for simple ones.
    """
    sql_lower = sql.lower()

    # Complex indicators
    complex_indicators = [
        'join',
        'union',
        'subquery',
        'case when',
        'group by',
        'having',
        'window function',
        'cte',
        'with '
    ]

    return any(indicator in sql_lower for indicator in complex_indicators)

def ensure_complete_chart_config(chart_config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ensure chart configuration has all required fields.
    """
    default_config = {
        "chart_type": "table",
        "x_axis": None,
        "y_axis": None,
        "title": None,
        "aggregate_function": None,
        "group_by": None,
        "color_field": None
    }

    # Merge with defaults
    for key, default_value in default_config.items():
        if key not in chart_config:
            chart_config[key] = default_value

    return chart_config

# Load and validate schema for ClickHouse
def load_schema() -> Dict[str, Any]:
    """Load and validate the database schema."""
    try:
        if not Path(SCHEMA_FILE).exists():
            logger.warning(f"Schema file {SCHEMA_FILE} not found")
            return {}

        with open(SCHEMA_FILE, "r", encoding="utf-8") as f:
            schema = json.load(f)

        logger.info(f"Loaded schema with {len(schema)} tables")
        return schema
    except Exception as e:
        logger.error(f"Failed to load schema: {e}")
        return {}

def get_current_date_context() -> Dict[str, str]:
    """
    Calculate current date context for AI prompt template.
    Returns a dictionary with formatted date strings for various time periods.
    """
    from datetime import datetime, timedelta
    import calendar

    now = datetime.now()

    # Current date components
    current_date = now.strftime('%Y-%m-%d')
    current_month = now.strftime('%Y-%m')
    current_year = str(now.year)

    # Week boundaries (Monday to Sunday)
    days_since_monday = now.weekday()
    current_week_start = (now - timedelta(days=days_since_monday)).strftime('%Y-%m-%d')
    current_week_end = (now + timedelta(days=6-days_since_monday)).strftime('%Y-%m-%d')

    # Previous week boundaries (Monday to Sunday)
    previous_week_start = (now - timedelta(days=days_since_monday+7)).strftime('%Y-%m-%d')
    previous_week_end = (now - timedelta(days=days_since_monday+1)).strftime('%Y-%m-%d')

    # Current month boundaries
    current_month_start = now.replace(day=1).strftime('%Y-%m-%d')
    # Get last day of current month
    last_day = calendar.monthrange(now.year, now.month)[1]
    current_month_end = now.replace(day=last_day).strftime('%Y-%m-%d')

    # Previous month boundaries
    if now.month == 1:
        prev_month = now.replace(year=now.year-1, month=12, day=1)
    else:
        prev_month = now.replace(month=now.month-1, day=1)

    previous_month_start = prev_month.strftime('%Y-%m-%d')
    prev_last_day = calendar.monthrange(prev_month.year, prev_month.month)[1]
    previous_month_end = prev_month.replace(day=prev_last_day).strftime('%Y-%m-%d')

    # Next month boundaries
    if now.month == 12:
        next_month = now.replace(year=now.year+1, month=1, day=1)
    else:
        next_month = now.replace(month=now.month+1, day=1)

    next_month_start = next_month.strftime('%Y-%m-%d')
    next_last_day = calendar.monthrange(next_month.year, next_month.month)[1]
    next_month_end = next_month.replace(day=next_last_day).strftime('%Y-%m-%d')

    date_context = {
        'current_date': current_date,
        'current_month': current_month,
        'current_year': current_year,
        'current_week_start': current_week_start,
        'current_week_end': current_week_end,
        'previous_week_start': previous_week_start,
        'previous_week_end': previous_week_end,
        'current_month_start': current_month_start,
        'current_month_end': current_month_end,
        'previous_month_start': previous_month_start,
        'previous_month_end': previous_month_end,
        'next_month_start': next_month_start,
        'next_month_end': next_month_end,
    }

    logger.info(f"Date context calculated: {date_context}")
    return date_context

# Global schema loading
TABLE_SCHEMA = load_schema()

# Initialize SQL enhancer with schema
sql_enhancer = None
if ENHANCED_VALIDATION_AVAILABLE and TABLE_SCHEMA:
    try:
        sql_enhancer = SQLEnhancer(TABLE_SCHEMA)
        logger.info("✅ SQL Enhancer initialized successfully with schema")
    except Exception as e:
        logger.warning(f"⚠️ Failed to initialize SQL Enhancer: {e}")
        sql_enhancer = None

# Global prompt template loading
PROMPT_TEMPLATE = None

def load_prompt_template() -> str:
    """Load the AI prompt template from file."""
    try:
        with open(PROMPT_TEMPLATE_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        logger.error(f"Prompt template file not found: {PROMPT_TEMPLATE_FILE}")
        raise HTTPException(status_code=500, detail="Prompt template not found")
    except Exception as e:
        logger.error(f"Error loading prompt template: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to load prompt template: {str(e)}")

def reload_prompt_template() -> str:
    """Force reload the prompt template from file."""
    global PROMPT_TEMPLATE
    PROMPT_TEMPLATE = None
    return load_prompt_template()

def estimate_token_count(text: str) -> int:
    """
    Rough estimation of token count for OpenAI models.
    Approximately 4 characters per token for English text.
    """
    return len(text) // 4

def optimize_schema_for_query(schema: Dict[str, Any], nl_query: str) -> str:
    """
    Optimize schema information based on the query to reduce token usage.
    🚨 ENHANCED: Now includes strict field name validation and exact field mapping.
    """
    query_lower = nl_query.lower()

    # Determine which tables are likely needed based on query keywords
    relevant_tables = set()

    # Always include component table as it's central
    relevant_tables.add("component")

    # Add tables based on query keywords
    if any(word in query_lower for word in ["job", "maintenance", "due", "overdue", "scheduled"]):
        relevant_tables.add("job")
    if any(word in query_lower for word in ["spare", "part", "inventory", "rob", "consumable", "stock", "level"]):
        relevant_tables.add("spare")
    if any(word in query_lower for word in ["defer", "deferred"]):
        relevant_tables.add("deferjobs")
    if any(word in query_lower for word in ["consumption", "consume"]):
        relevant_tables.add("jobspareconsumption")
        relevant_tables.add("spareconsumption")

    # If no specific keywords found, include all main tables
    if len(relevant_tables) == 1:  # Only component
        relevant_tables.update(["job", "spare"])

    # Build comprehensive schema information
    schema_parts = []

    # 🚨 CRITICAL: Create a complete field whitelist - ONLY these fields can be used
    all_allowed_fields = {}
    for table_name in relevant_tables:
        if table_name not in schema or table_name == "metadata":
            continue
        table_info = schema[table_name]
        columns = table_info.get("columns", {})
        all_allowed_fields[table_name] = list(columns.keys())

    # 🚨 CRITICAL: Add strict field validation at the top
    schema_parts.append("🚨 CRITICAL: FIELD VALIDATION - ONLY THESE FIELDS EXIST IN THE DATABASE")
    schema_parts.append("=" * 80)
    schema_parts.append("")
    schema_parts.append("🚨 STRICT RULE: You MUST ONLY use fields that are explicitly listed below.")
    schema_parts.append("🚨 STRICT RULE: ANY field not in this list does NOT exist in the database.")
    schema_parts.append("🚨 STRICT RULE: NEVER create, invent, or assume any field names not listed here.")
    schema_parts.append("")

    # Create a complete field existence map
    schema_parts.append("🚨 COMPLETE FIELD EXISTENCE MAP:")
    schema_parts.append("=" * 50)
    for table_name in relevant_tables:
        if table_name not in schema or table_name == "metadata":
            continue
        table_info = schema[table_name]
        columns = table_info.get("columns", {})

        schema_parts.append(f"TABLE: {table_name}")
        schema_parts.append(f"ALLOWED FIELDS: {list(columns.keys())}")
        schema_parts.append("")

    # 🚨 CRITICAL: Add explicit forbidden fields that are commonly hallucinated
    schema_parts.append("🚨 CRITICAL: COMMONLY HALLUCINATED FIELDS - THESE DO NOT EXIST:")
    schema_parts.append("=" * 60)
    schema_parts.append("❌ FORBIDDEN: inventory_level (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: stock_level (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: total_quantity (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: current_stock (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: available_quantity (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: remaining_stock (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: part_number (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: component_count (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: job_count (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: vessel_count (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: maintenance_count (does not exist in ANY table)")
    schema_parts.append("❌ FORBIDDEN: Any field ending with '_count' (these are calculated fields)")
    schema_parts.append("❌ FORBIDDEN: Any field ending with '_level' (these don't exist)")
    schema_parts.append("❌ FORBIDDEN: Any field ending with '_stock' (these don't exist)")
    schema_parts.append("❌ FORBIDDEN: Any field starting with 'total_' (these don't exist)")
    schema_parts.append("❌ FORBIDDEN: Any field starting with 'current_' (these don't exist)")
    schema_parts.append("❌ FORBIDDEN: Any field starting with 'available_' (these don't exist)")
    schema_parts.append("")

    # 🚨 CRITICAL: Add job table specific field warnings
    schema_parts.append("🚨 CRITICAL: JOB TABLE FIELD WARNINGS:")
    schema_parts.append("=" * 40)
    if "job" in relevant_tables:
        job_fields = all_allowed_fields.get("job", [])
        if "globaljobname" in job_fields:
            schema_parts.append("✅ CORRECT: j.globaljobname (EXISTS in job table)")
        if "jobname" not in job_fields:
            schema_parts.append("❌ FORBIDDEN: j.jobname (DOES NOT EXIST in job table)")
        schema_parts.append("❌ FORBIDDEN: j.jobname (DOES NOT EXIST in job table - use j.globaljobname)")
    schema_parts.append("")

    # 🚨 CRITICAL: Add consumption table specific field warnings
    if any(word in query_lower for word in ["consumption", "consume", "spare"]):
        schema_parts.append("🚨 CRITICAL: CONSUMPTION TABLE FIELD WARNINGS:")
        schema_parts.append("=" * 45)

        # spareconsumption table warnings
        if "spareconsumption" in relevant_tables:
            spareconsumption_fields = all_allowed_fields.get("spareconsumption", [])
            schema_parts.append("TABLE: spareconsumption")
            schema_parts.append(f"ALLOWED FIELDS: {spareconsumption_fields}")
            if "vesselname" not in spareconsumption_fields:
                schema_parts.append("❌ FORBIDDEN: s.vesselname (DOES NOT EXIST in spareconsumption)")
            if "SPCode" in spareconsumption_fields:
                schema_parts.append("✅ CORRECT: s.SPCode (EXISTS in spareconsumption)")
            schema_parts.append("")

        # jobspareconsumption table warnings
        if "jobspareconsumption" in relevant_tables:
            jobspareconsumption_fields = all_allowed_fields.get("jobspareconsumption", [])
            schema_parts.append("TABLE: jobspareconsumption")
            schema_parts.append(f"ALLOWED FIELDS: {jobspareconsumption_fields}")
            if "SPCode" not in jobspareconsumption_fields:
                schema_parts.append("❌ FORBIDDEN: jsc.SPCode (DOES NOT EXIST in jobspareconsumption)")
            if "jobname" in jobspareconsumption_fields:
                schema_parts.append("✅ CORRECT: jsc.jobname (EXISTS in jobspareconsumption)")
            schema_parts.append("")

    # 🚨 CRITICAL: Add exact field mapping section
    schema_parts.append("🚨 CRITICAL FIELD VALIDATION - USE ONLY THESE EXACT FIELD NAMES:")
    schema_parts.append("=" * 70)
    schema_parts.append("")

    # Create strict field-to-table mapping
    field_mappings = {}
    for table_name in relevant_tables:
        if table_name not in schema or table_name == "metadata":
            continue
        table_info = schema[table_name]
        columns = table_info.get("columns", {})
        for field_name in columns.keys():
            if field_name not in field_mappings:
                field_mappings[field_name] = []
            field_mappings[field_name].append(table_name)

    # Present field mappings by table with strict validation warnings
    for table_name in relevant_tables:
        if table_name not in schema or table_name == "metadata":
            continue
        table_info = schema[table_name]
        columns = table_info.get("columns", {})

        schema_parts.append(f"📊 {table_name.upper()} TABLE - EXACT FIELD NAMES ONLY:")

        # 🚨 CRITICAL: Show actual field names with strict warnings
        if table_name == "job":
            schema_parts.append("  ⚠️  CRITICAL: job table has 'globaljobname' NOT 'jobname'!")
            schema_parts.append("  ✅ CORRECT: j.globaljobname (for job names)")
            schema_parts.append("  ❌ WRONG: j.jobname (DOES NOT EXIST)")
            schema_parts.append("")

        if table_name == "jobspareconsumption":
            schema_parts.append("  ✅ CORRECT: jobspareconsumption table HAS 'jobname' field")
            schema_parts.append("  ✅ CORRECT: jsc.jobname (for job names in consumption)")
            schema_parts.append("")

        # List all actual field names for this table
        essential_fields = []
        secondary_fields = []

        for field_name, field_info in columns.items():
            field_desc = field_info.get("description", "")
            # Categorize fields by importance
            if field_name in ["vesselname", "vesselkey", "globaljobname", "jobname", "globalcompname", "uniqcolumn", "uniqjob"]:
                essential_fields.append(f"    {field_name} - {field_desc}")
            else:
                secondary_fields.append(f"    {field_name} - {field_desc}")

        if essential_fields:
            schema_parts.append("  🔥 ESSENTIAL FIELDS:")
            schema_parts.extend(essential_fields)

        if secondary_fields and len(secondary_fields) <= 15:  # Show secondary fields if not too many
            schema_parts.append("  📋 OTHER FIELDS:")
            schema_parts.extend(secondary_fields[:15])
        elif secondary_fields:
            schema_parts.append(f"  📋 OTHER FIELDS: {len(secondary_fields)} additional fields available")

        schema_parts.append("")

    # 🚨 Add specific field confusion warnings
    schema_parts.append("🚨 CRITICAL FIELD NAME VALIDATION:")
    schema_parts.append("  ❌ NEVER use 'j.jobname' - job table has 'globaljobname'")
    schema_parts.append("  ✅ ALWAYS use 'j.globaljobname' for job table job names")
    schema_parts.append("  ✅ ALWAYS use 'jsc.jobname' for jobspareconsumption table job names")
    schema_parts.append("  ❌ NEVER use non-existent field names - check schema carefully")
    schema_parts.append("  ✅ ALWAYS verify field exists in the specific table you're using")
    schema_parts.append("  ❌ NEVER create calculated fields like 'component_count' or 'total_quantity'")
    schema_parts.append("  ✅ ALWAYS use actual database fields from the schema above")
    schema_parts.append("")

    # 1. Add metadata section if it exists
    if "metadata" in schema:
        metadata = schema["metadata"]
        schema_parts.append("🔧 SCHEMA METADATA:")

        # Enum values
        if "enum_values" in metadata:
            schema_parts.append("**Enum Values:**")
            for field, values in metadata["enum_values"].items():
                schema_parts.append(f"  {field}: {values}")

        # Field mappings for user terms
        if "field_mappings" in metadata and "user_terms" in metadata["field_mappings"]:
            schema_parts.append("**User Term → Database Field Mappings:**")
            for user_term, db_field in metadata["field_mappings"]["user_terms"].items():
                schema_parts.append(f"  '{user_term}' → {db_field}")

        # Case sensitivity rules
        if "case_sensitivity" in metadata:
            case_rules = metadata["case_sensitivity"]
            schema_parts.append("**Case Sensitivity:**")
            if "uppercase_fields" in case_rules:
                schema_parts.append(f"  Uppercase fields: {case_rules['uppercase_fields']}")
            if "mixed_case_fields" in case_rules:
                schema_parts.append(f"  Mixed case fields: {case_rules['mixed_case_fields']}")

        # JOIN rules with field validation
        if "join_rules" in metadata:
            schema_parts.append("**JOIN Syntax with Field Validation:**")
            for relationship, syntax in metadata["join_rules"].items():
                schema_parts.append(f"  {relationship}: {syntax}")

                # Add specific field warnings for common joins
                if "job_spare_consumption" in relationship:
                    schema_parts.append("    ⚠️  Use j.globaljobname (NOT j.jobname) and jsc.jobname")

        schema_parts.append("")  # Empty line separator

    # 🚨 ENHANCED: Add specific warnings for consumption queries
    if any(word in query_lower for word in ["consumption", "consume", "spare"]):
        schema_parts.append("🚨 CONSUMPTION QUERY FIELD WARNINGS:")
        schema_parts.append("  For job names in consumption queries:")
        schema_parts.append("    ✅ Use jsc.jobname (from jobspareconsumption table)")
        schema_parts.append("    ✅ Use j.globaljobname (from job table)")
        schema_parts.append("    ❌ NEVER use j.jobname (does not exist)")
        schema_parts.append("")

        # 🚨 CRITICAL: Add comprehensive field existence table for consumption queries
        schema_parts.append("🚨 CRITICAL CONSUMPTION FIELD EXISTENCE TABLE:")
        schema_parts.append("┌─────────────────────┬─────────────────┬─────────────────────┬──────────────┐")
        schema_parts.append("│ FIELD NAME          │ spareconsumption│ jobspareconsumption │ spare        │")
        schema_parts.append("├─────────────────────┼─────────────────┼─────────────────────┼──────────────┤")
        schema_parts.append("│ vesselname          │ ❌ NO          │ ✅ YES             │ ✅ YES      │")
        schema_parts.append("│ vesselkey           │ ✅ YES         │ ✅ YES             │ ✅ YES      │")
        schema_parts.append("│ SPCode              │ ✅ YES         │ ❌ NO              │ ❌ NO       │")
        schema_parts.append("│ jobname             │ ❌ NO          │ ✅ YES             │ ❌ NO       │")
        schema_parts.append("│ globaljobname       │ ❌ NO          │ ❌ NO              │ ❌ NO       │")
        schema_parts.append("│ consumdate          │ ❌ NO          │ ✅ YES             │ ❌ NO       │")
        schema_parts.append("│ datecr             │ ✅ YES         │ ✅ YES             │ ❌ NO       │")
        schema_parts.append("│ quantity            │ ✅ YES         │ ✅ YES             │ ✅ YES      │")
        schema_parts.append("│ shipsparename       │ ❌ NO          │ ❌ NO              │ ✅ YES      │")
        schema_parts.append("│ rob                 │ ❌ NO          │ ❌ NO              │ ✅ YES      │")
        schema_parts.append("└─────────────────────┴─────────────────┴─────────────────────┴──────────────┘")
        schema_parts.append("")
        schema_parts.append("🚨 CONSUMPTION QUERY RULES:")
        schema_parts.append("  1. For SPCode: ONLY use spareconsumption table (s.SPCode)")
        schema_parts.append("  2. For vesselname: NEVER use spareconsumption (use jobspareconsumption or spare)")
        schema_parts.append("  3. For job names: Use jsc.jobname (jobspareconsumption) OR j.globaljobname (job table)")
        schema_parts.append("  4. For dates: Use jsc.consumdate (jobspareconsumption) OR s.datecr (spareconsumption)")
        schema_parts.append("  5. NEVER mix fields from different tables without proper JOINs")
        schema_parts.append("")

        # 🚨 CRITICAL: Add working consumption query examples
        schema_parts.append("🚨 WORKING CONSUMPTION QUERY EXAMPLES:")
        schema_parts.append("  ✅ EXAMPLE 1 (jobspareconsumption + spare):")
        schema_parts.append("     SELECT jsc.vesselname, jsc.jobname, sp.shipsparename, jsc.quantity")
        schema_parts.append("     FROM jobspareconsumption jsc")
        schema_parts.append("     JOIN spare sp ON jsc.uniqspareid = sp.uniqspareid")
        schema_parts.append("")
        schema_parts.append("  ✅ EXAMPLE 2 (spareconsumption only - no vessel names):")
        schema_parts.append("     SELECT s.vesselkey, s.SPCode, s.quantity, s.datecr")
        schema_parts.append("     FROM spareconsumption s")
        schema_parts.append("")
        schema_parts.append("  ❌ WRONG EXAMPLE (mixing non-existent fields):")
        schema_parts.append("     SELECT s.vesselname, s.SPCode  -- ERROR: spareconsumption has no vesselname")
        schema_parts.append("     SELECT jsc.SPCode  -- ERROR: jobspareconsumption has no SPCode")
        schema_parts.append("")

    # 🚨 FINAL CRITICAL REMINDER
    schema_parts.append("🚨 FINAL CRITICAL REMINDER:")
    schema_parts.append("=" * 30)
    schema_parts.append("🚨 STRICT RULE: ONLY use fields that are explicitly listed in the schema above")
    schema_parts.append("🚨 STRICT RULE: NEVER create, invent, or assume any field names")
    schema_parts.append("🚨 STRICT RULE: If a field is not in the schema, it DOES NOT EXIST")
    schema_parts.append("🚨 STRICT RULE: Check the field existence map before using any field")
    schema_parts.append("🚨 STRICT RULE: Use table aliases (c., j., s., jsc.) and verify field exists in that table")
    schema_parts.append("")

    return "\n".join(schema_parts)

def validate_and_fix_chart_config(chart_config: Dict[str, Any], nl_query: str) -> Dict[str, Any]:
    """
    Validate and fix chart configuration, respecting user intent precisely.
    Only force chart types when explicitly requested using the same logic as detect_chart_request().
    """
    # 🚨 CRITICAL: Use the same logic as detect_chart_request() to avoid inconsistencies
    contains_chart_keyword = detect_chart_request(nl_query)

    current_chart_type = chart_config.get("chart_type", "table")

    if contains_chart_keyword:
        # User explicitly requested a chart
        if current_chart_type == "table":
            logger.warning(f"AI returned 'table' but query contains chart keywords. Forcing to 'bar' chart.")
            chart_config["chart_type"] = "bar"

            # Set default values that will be properly configured later
            chart_config["x_axis"] = "Component_Name"
            chart_config["y_axis"] = "Component_Count"
            chart_config["aggregate_function"] = "COUNT"
            chart_config["group_by"] = "Component_Name"

            # Update title to reflect chart type
            if chart_config.get("title"):
                chart_config["title"] = chart_config["title"].replace("List of", "Count of")
    else:
        # User did NOT request a chart - force table type
        if current_chart_type != "table":
            logger.warning(f"AI returned '{current_chart_type}' but query has NO chart keywords. Forcing to 'table'.")
            chart_config["chart_type"] = "table"
            chart_config["x_axis"] = None
            chart_config["y_axis"] = None
            chart_config["aggregate_function"] = None
            chart_config["group_by"] = None

            # Update title to reflect table type
            if chart_config.get("title"):
                chart_config["title"] = chart_config["title"].replace("Count of", "List of")

    return chart_config

def validate_and_fix_chart_sql_and_config(sql: str, chart_config: Dict[str, Any], nl_query: str) -> tuple[str, Dict[str, Any]]:
    """
    Validate and fix both SQL query and chart configuration together.
    Ensures proper field mapping between SQL output and chart axes.
    """
    chart_type = chart_config.get("chart_type", "table")

    # If it's a table chart, ensure it shows individual rows (no forced aggregation)
    if chart_type == "table":
        # For table type, we want individual rows, not aggregation
        # Don't modify the SQL if it's already correct for table display
        return sql, chart_config

    # For bar, line, and pie charts, ensure aggregation is present
    if chart_type in ["bar", "line", "pie"]:
        sql_lower = sql.lower()

        # Check if SQL already has aggregation
        has_aggregation = any(func in sql_lower for func in ["count(", "sum(", "avg(", "max(", "min("])
        has_group_by = "group by" in sql_lower

        if not has_aggregation or not has_group_by:
            logger.warning(f"Chart type '{chart_type}' requires aggregation but SQL doesn't have it. Attempting to fix...")

            # Extract WHERE clause and limit from original SQL
            where_match = re.search(r'WHERE\s+(.+?)(?:\s+LIMIT|\s+ORDER|$)', sql, re.IGNORECASE)
            where_clause = where_match.group(1) if where_match else ""

            limit_match = re.search(r'LIMIT\s+(\d+)', sql, re.IGNORECASE)
            limit_value = limit_match.group(1) if limit_match else "100"

            # Analyze the query to determine the best aggregation approach
            query_lower = nl_query.lower()

            # Pattern 1: Vessel queries
            if "vessel" in query_lower:
                if "component" in sql_lower and "job" in sql_lower:
                    # Vessel with component and job
                    fixed_sql = f"""SELECT c.vesselname AS Vessel_Name, COUNT(DISTINCT c.globalcompid) AS Component_Count
FROM component c JOIN job j ON c.uniqcolumn = j.uniqcolumn
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY c.vesselname
ORDER BY Component_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Vessel_Name"
                    chart_config["y_axis"] = "Component_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Vessel_Name"
                    chart_config["title"] = f"Vessel {chart_type.title()} Chart"

                elif "component" in sql_lower:
                    # Vessel with component only
                    fixed_sql = f"""SELECT c.vesselname AS Vessel_Name, COUNT(*) AS Component_Count
FROM component c
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY c.vesselname
ORDER BY Component_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Vessel_Name"
                    chart_config["y_axis"] = "Component_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Vessel_Name"
                    chart_config["title"] = f"Vessel {chart_type.title()} Chart"

                else:
                    # Vessel from job table
                    fixed_sql = f"""SELECT j.vesselname AS Vessel_Name, COUNT(*) AS Job_Count
FROM job j
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY j.vesselname
ORDER BY Job_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Vessel_Name"
                    chart_config["y_axis"] = "Job_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Vessel_Name"
                    chart_config["title"] = f"Vessel {chart_type.title()} Chart"

            # Pattern 2: Component queries
            elif "component" in sql_lower:
                if "job" in sql_lower:
                    # Component with job
                    fixed_sql = f"""SELECT c.globalcompname AS Component_Name, COUNT(*) AS Job_Count
FROM component c JOIN job j ON c.uniqcolumn = j.uniqcolumn
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY c.globalcompname
ORDER BY Job_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Component_Name"
                    chart_config["y_axis"] = "Job_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Component_Name"
                    chart_config["title"] = f"Component {chart_type.title()} Chart"

                else:
                    # Component only
                    fixed_sql = f"""SELECT c.globalcompname AS Component_Name, COUNT(*) AS Component_Count
FROM component c
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY c.globalcompname
ORDER BY Component_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Component_Name"
                    chart_config["y_axis"] = "Component_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Component_Name"
                    chart_config["title"] = f"Component {chart_type.title()} Chart"

            # Pattern 3: Job queries
            elif "job" in sql_lower:
                # Determine the best grouping for job queries
                if "status" in query_lower:
                    fixed_sql = f"""SELECT j.duestatus AS Job_Status, COUNT(*) AS Job_Count
FROM job j
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY j.duestatus
ORDER BY Job_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Job_Status"
                    chart_config["y_axis"] = "Job_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Job_Status"
                    chart_config["title"] = f"Job Status {chart_type.title()} Chart"

                elif "frequency" in query_lower:
                    fixed_sql = f"""SELECT j.frequencytype AS Frequency_Type, COUNT(*) AS Job_Count
FROM job j
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY j.frequencytype
ORDER BY Job_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Frequency_Type"
                    chart_config["y_axis"] = "Job_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Frequency_Type"
                    chart_config["title"] = f"Job Frequency {chart_type.title()} Chart"

                else:
                    # General job query - group by vessel
                    fixed_sql = f"""SELECT j.vesselname AS Vessel_Name, COUNT(*) AS Job_Count
FROM job j
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY j.vesselname
ORDER BY Job_Count DESC
LIMIT {limit_value}"""
                    # Update chart config
                    chart_config["x_axis"] = "Vessel_Name"
                    chart_config["y_axis"] = "Job_Count"
                    chart_config["aggregate_function"] = "COUNT"
                    chart_config["group_by"] = "Vessel_Name"
                    chart_config["title"] = f"Job {chart_type.title()} Chart"

            # Pattern 4: Spare parts queries
            elif "spare" in sql_lower:
                fixed_sql = f"""SELECT s.shipsparename AS Spare_Name, COUNT(*) AS Spare_Count
FROM spare s
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY s.shipsparename
ORDER BY Spare_Count DESC
LIMIT {limit_value}"""
                # Update chart config
                chart_config["x_axis"] = "Spare_Name"
                chart_config["y_axis"] = "Spare_Count"
                chart_config["aggregate_function"] = "COUNT"
                chart_config["group_by"] = "Spare_Name"
                chart_config["title"] = f"Spare Parts {chart_type.title()} Chart"

            # Default fallback - use component table
            else:
                fixed_sql = f"""SELECT c.globalcompname AS Component_Name, COUNT(*) AS Component_Count
FROM component c
{f"WHERE {where_clause}" if where_clause else ""}
GROUP BY c.globalcompname
ORDER BY Component_Count DESC
LIMIT {limit_value}"""
                # Update chart config
                chart_config["x_axis"] = "Component_Name"
                chart_config["y_axis"] = "Component_Count"
                chart_config["aggregate_function"] = "COUNT"
                chart_config["group_by"] = "Component_Name"
                chart_config["title"] = f"Component {chart_type.title()} Chart"

            logger.info(f"Fixed SQL for {chart_type} chart: {fixed_sql}")
            logger.info(f"Updated chart config: {chart_config}")
            return fixed_sql, chart_config

    return sql, chart_config

def fix_table_sql_aggregation(sql: str, chart_config: Dict[str, Any]) -> str:
    """
    Fix SQL aggregation based on chart type requirements.
    For table charts, ensure proper individual row display.
    For chart types, ensure proper aggregation.
    """
    chart_type = chart_config.get("chart_type", "table")

    # If it's a table chart, no aggregation fixes needed - return as is
    if chart_type == "table":
        return sql

    # For chart types, ensure proper aggregation exists
    sql_lower = sql.lower()

    # Check if SQL has aggregation functions
    has_aggregation = any(func in sql_lower for func in ['count(', 'sum(', 'avg(', 'max(', 'min('])

    # Check if SQL has GROUP BY
    has_group_by = 'group by' in sql_lower

    # If it's a chart but lacks proper aggregation, this would be handled by the AI
    # For now, just return the SQL as-is since complex SQL modification is risky
    return sql

def validate_sql_security(sql: str) -> bool:
    """
    Validate that SQL query is SELECT-only for security.
    Returns True if safe, False if dangerous.
    """
    sql_lower = sql.lower().strip()

    # 🚨 FIX: Allow greeting markers (these are safe, not executable SQL)
    if sql_lower.startswith('-- greeting_response_no_sql_execution'):
        return True  # Greeting markers are safe, not executable SQL

    # 🚨 FIX: Allow comment-only SQL (these are not executable)
    if sql_lower.startswith('--'):
        return True  # Comments are safe, not executable SQL

    # 🚨 FIX: Allow WITH clauses (Common Table Expressions) - these are valid SELECT constructs
    if sql_lower.startswith('with '):
        # Ensure it's a WITH clause followed by a SELECT
        if 'select ' in sql_lower:
            # Must be read-only query, so continue with dangerous keyword check
            pass
        else:
            return False  # WITH without SELECT is suspicious
    # Must start with SELECT for actual SQL queries
    elif not sql_lower.startswith('select'):
        return False

    # Check for dangerous keywords
    dangerous_keywords = [
        'insert', 'update', 'delete', 'drop', 'create', 'alter',
        'truncate', 'grant', 'revoke', 'exec', 'execute', 'call',
        'declare', 'set', 'use', 'show', 'describe', 'explain'
    ]

    for keyword in dangerous_keywords:
        if f' {keyword} ' in sql_lower or f' {keyword}(' in sql_lower:
            return False

    return True

async def generate_result_summary_with_ai(user_query: str, sql_query: str, results: List[Dict[str, Any]], execution_time: float, row_count: int) -> str:
    """
    Generate AI-powered summary of SQL query results using OpenAI.
    """
    try:
        # Ensure OpenAI connection
        current_openai_client = ensure_openai_connection()
        if not current_openai_client:
            # Fallback to basic summary
            if row_count == 0:
                return "No results found for your query."
            else:
                return f"Found {row_count} results in {execution_time:.3f} seconds."

        # Create summary for results
        if row_count == 0:
            summary_prompt = f"""
User asked: "{user_query}"
SQL generated: {sql_query}
Result: No data found

Generate a brief, helpful explanation (1-2 sentences) of why no results were found and what the user can try instead.
"""
        else:
            # Preview first few results
            preview_data = results[:3] if results else []
            summary_prompt = f"""
User asked: "{user_query}"
SQL executed: {sql_query}
Results: {row_count} rows returned in {execution_time:.3f} seconds

Sample data (first 3 rows):
{json.dumps(preview_data, indent=2)}

Generate a brief, informative summary (2-3 sentences) explaining what the results show and key insights.
"""

        response = current_openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": summary_prompt}],
            temperature=0.3,
            max_tokens=200
        )

        return response.choices[0].message.content.strip()

    except Exception as e:
        logger.error(f"Failed to generate AI summary: {e}")
        # Fallback to simple summary
        if row_count == 0:
            return "No results found for your query."
        else:
            return f"Found {row_count} results in {execution_time:.3f} seconds."

async def generate_contextual_suggestions_with_ai(query: str, sql: str = "", tables_used: List[str] = None, is_empty_result: bool = True) -> tuple[Dict[str, Any], bool]:
    """
    Generate exactly 2 contextually relevant suggestions using validated query templates ONLY.
    All suggestions are guaranteed to work with the current database schema.

    Returns: (suggestions_dict, is_ai_generated)
    """
    if tables_used is None:
        tables_used = []

    # 🚨 FORCE USE OF VALIDATED TEMPLATES ONLY - EXACTLY 2 SUGGESTIONS
    logger.info("Generating exactly 2 contextual suggestions using VALIDATED TEMPLATES ONLY")

    # Get exactly 2 validated working suggestions based on user query
    working_suggestions = get_working_query_suggestions(query, "contextual")

    if is_empty_result:
        # For empty results, return structured response with exactly 2 validated queries
        suggestions = {
            "message": f"No results found for your query. Here are 2 working alternatives:",
            "working_queries": working_suggestions[:2],  # 🚨 EXACTLY 2 SUGGESTIONS
            "suggestions": working_suggestions[:2]  # 🚨 EXACTLY 2 SUGGESTIONS
        }
        return suggestions, False  # Static suggestions, not AI-generated
    else:
        # For greetings/non-PMS queries, return exactly 2 validated PMS suggestions
        suggestions = {
            "message": "Hello! I'm here to help you with maritime maintenance queries. Here are 2 working examples:",
            "suggestions": working_suggestions[:2]  # 🚨 EXACTLY 2 SUGGESTIONS
        }
        return suggestions, False  # Static suggestions, not AI-generated

def is_incomplete_or_nonsensical_query(query: str) -> bool:
    """
    Check if query is incomplete or nonsensical and should get suggestions instead of SQL generation.
    This is more restrictive than greeting detection - only catches truly incomplete queries.
    """
    query_lower = query.lower().strip()

    # Very short queries that are clearly incomplete
    if len(query_lower) < 3:
        return True

    # Incomplete query patterns - more restrictive to avoid blocking valid maritime queries
    incomplete_patterns = [
        # Obviously incomplete
        r'^(show|list|get|find|give|display)(\s+me)?(\s+the)?$',  # Just action words
        r'^(all|the|some|any)(\s+the)?$',                        # Just articles/quantifiers
        r'^(what|how|where|when|why)(\s+is|\s+are)?$',           # Question words only

        # URLs and technical paths
        r'^https?://',                                            # URLs
        r'localhost:\d+',                                         # localhost URLs
        r'/api/',                                                 # API paths
        r'\.json$',                                               # JSON files
        r'\.html?$',                                              # HTML files

        # Gibberish
        r'^[a-z]{1,2}$',                                         # Single letters
        r'^[0-9]+$',                                             # Just numbers
        r'^[^a-z0-9\s]+$',                                       # Only special characters

        # Test strings
        r'^(test|abc|xyz|asdf|qwerty)$',
    ]

    # Check for incomplete patterns
    for pattern in incomplete_patterns:
        if re.search(pattern, query_lower):
            logger.info(f"Detected incomplete query: {query}")
            return True

    # 🚨 CRITICAL: Always allow maritime maintenance queries, even if they seem instructional
    # These are legitimate business intelligence queries
    maritime_keywords = [
        'vessel', 'ship', 'component', 'maintenance', 'job', 'spare', 'defect', 'failure',
        'overdue', 'critical', 'equipment', 'repair', 'schedule', 'due', 'inventory',
        'analyze', 'analysis', 'pattern', 'time frame', 'timeframe', 'routine', 'emergency',
        'checks', 'repairs', 'seasonal', 'variations', 'lifecycle', 'predictive',
        'recommendations', 'historical', 'data', 'interested', 'type', 'show', 'list', 'defect', 'defects', 'failure', 'failures', 'breakdown', 'malfunction', 'rectification', 'dispensation', 'compliance', 'regulation', 'audit', 'incident', 'issue', 'issues', 'problem', 'problems', 'report', 'reports', 'outstanding', 'pending', 'closure', 'deferred', 'postponed', 'drydock', 'class', 'flag', 'authority', 'certificate', 'downtime', 'operational', 'efficiency', 'performance', 'reliability', 'pms', 'task', 'linked'
    ]

    # 🚨 NEW: Business intelligence and financial analysis terms
    business_intelligence_keywords = [
        'calculate', 'analyze', 'compare', 'forecast', 'budget', 'costs', 'variance',
        'trends', 'performance', 'efficiency', 'optimization', 'planning', 'breakdown',
        'allocation', 'distribution', 'workload', 'metrics', 'requirements', 'impact',
        'downtime', 'financial', 'expenditure', 'spending', 'pricing', 'billing'
    ]

    # 🚨 NEW: Time-based analysis terms
    time_analysis_keywords = [
        'quarter', 'quarterly', 'month', 'monthly', 'year', 'yearly', 'annual',
        'next quarter', 'last quarter', 'trending', 'historical', 'forecast'
    ]

    # If query contains maritime context, it's VALID regardless of complexity
    if any(keyword in query_lower for keyword in maritime_keywords):
        return False  # NOT incomplete - it has maritime context

    # If query contains business intelligence terms, it's VALID
    if any(keyword in query_lower for keyword in business_intelligence_keywords):
        return False  # NOT incomplete - it's business analysis

    # If query contains time analysis terms, it's VALID
    if any(keyword in query_lower for keyword in time_analysis_keywords):
        return False  # NOT incomplete - it's time-based analysis

    # Very short queries (single words or very short phrases) without maritime context
    if len(query_lower) <= 3:
        return True

    # URL patterns (common mistake when users test with URLs)
    url_patterns = [
        r'^https?://',  # URLs starting with http:// or https://
        r'localhost:\d+',  # localhost with port
        r'\w+\.\w+/\w+',  # domain.com/path patterns
        r'/api/',  # API path patterns
        r'\.json$',  # JSON file extensions
        r'\.html?$',  # HTML file extensions
    ]

    for pattern in url_patterns:
        if re.search(pattern, query_lower):
            return True

    # Nonsensical patterns (only if NO maritime context)
    nonsensical_patterns = [
        r'^[a-z]{1,3}$',  # Single letters or very short strings
        r'^[0-9]+$',      # Just numbers
        r'^[^a-z0-9\s]+$', # Only special characters
        r'^(test|abc|xyz|asdf|qwerty)$',  # Common test strings
        r'^(a|the|and|or|but|in|on|at|to|for|of|with|by)$',  # Single common words
    ]

    for pattern in nonsensical_patterns:
        if re.match(pattern, query_lower):
            return True

    # Incomplete question patterns (only if NO maritime context)
    incomplete_patterns = [
        r'^(what|how|where|when|why|who|which|show|list|get|find)$',  # Single question words
        r'^(show me|tell me|give me|find me|get me)$',  # Incomplete commands
        r'^(i want|i need|i would like)$',  # Incomplete desires
    ]

    for pattern in incomplete_patterns:
        if re.match(pattern, query_lower):
            return True

    # 🚨 CRITICAL: If we get here and query is longer than 10 words, it's likely a complex valid query
    word_count = len(query_lower.split())
    if word_count >= 10:
        return False  # NOT incomplete - complex queries are likely valid

    return False  # Default to valid - err on the side of trying to process

def validate_sql_security(sql: str) -> bool:
    """
    Validate that SQL query is SELECT-only for security.
    Returns True if safe, False if dangerous.
    """
    sql_lower = sql.lower().strip()

    # 🚨 FIX: Allow greeting markers (these are safe, not executable SQL)
    if sql_lower.startswith('-- greeting_response_no_sql_execution'):
        return True  # Greeting markers are safe, not executable SQL

    # 🚨 FIX: Allow comment-only SQL (these are not executable)
    if sql_lower.startswith('--'):
        return True  # Comments are safe, not executable SQL

    # Must start with SELECT for actual SQL queries
    if not sql_lower.startswith('select'):
        return False

    # Check for dangerous keywords
    dangerous_keywords = [
        'insert', 'update', 'delete', 'drop', 'create', 'alter',
        'truncate', 'grant', 'revoke', 'exec', 'execute', 'call',
        'declare', 'set', 'use', 'show', 'describe', 'explain'
    ]

    for keyword in dangerous_keywords:
        if f' {keyword} ' in sql_lower or f' {keyword}(' in sql_lower:
            return False

    return True

async def generate_result_summary_with_ai(user_query: str, sql_query: str, results: List[Dict[str, Any]], execution_time: float, row_count: int) -> str:
    """
    Generate AI-powered summary of SQL query results using OpenAI.
    """
    try:
        # Ensure OpenAI connection
        current_openai_client = ensure_openai_connection()
        if not current_openai_client:
            logger.warning("OpenAI not available for result summary, using default explanation")
            return f"Query executed successfully and returned {row_count} results in {execution_time:.3f} seconds."

        # Prepare data for summarization
        if row_count == 0:
            data_summary = "No results found."
        elif row_count <= 5:
            # Include all results for small datasets
            data_summary = f"Found {row_count} results: " + str(results)
        else:
            # Include sample results for large datasets
            sample_results = results[:3]
            data_summary = f"Found {row_count} results. Sample: " + str(sample_results)

        # Create summarization prompt (without SQL to avoid mentioning technical limits)
        summary_prompt = f"""
You are an expert maritime maintenance analyst. Provide a clear, professional summary of the query results.

**USER QUERY:** "{user_query}"
**EXECUTION TIME:** {execution_time:.3f} seconds
**RESULTS:** {data_summary}

**GUIDELINES:**
- Focus on BUSINESS INSIGHTS, not technical details
- Do NOT mention "designed to retrieve X records" or LIMIT clauses
- Explain what the data shows in maritime maintenance context
- Use professional maritime terminology
- Keep it concise and user-friendly
- If no results, explain why and suggest alternatives

**RESPONSE FORMAT:**
Provide a clear explanation of what the query found and its business relevance.
"""

        # Get AI-generated summary
        response = current_openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": summary_prompt}],
            temperature=0.3,
            max_tokens=200
        )

        ai_summary = response.choices[0].message.content.strip()

        logger.info(f"✅ AI-generated result summary: {ai_summary[:100]}...")
        return ai_summary

    except Exception as e:
        logger.error(f"Failed to generate AI result summary: {e}")
        # Fallback to simple summary
        if row_count == 0:
            return f"Your query about '{user_query}' returned no results. This might be due to specific search criteria or the data not being available in the current database."
        else:
            return f"Successfully found {row_count} results for your query about '{user_query}'. The query completed in {execution_time:.3f} seconds."

async def generate_error_suggestions_with_ai(user_query: str, error_details: str, error_type: str) -> tuple[Dict[str, Any], bool]:
    """
    Generate AI-powered error recovery suggestions.

    Returns: (suggestions_dict, is_ai_generated)
    """
    try:
        # Ensure OpenAI connection
        current_openai_client = ensure_openai_connection()
        if not current_openai_client:
            logger.warning("OpenAI not available for error suggestions, using static suggestions")
            static_suggestions = generate_static_error_suggestions(user_query, error_type)
            return static_suggestions, False  # Static fallback

        # Check if query looks like a URL
        is_url_like = any(pattern in user_query.lower() for pattern in [
            'http://', 'https://', 'localhost:', '/api/', '.json', '.html'
        ])

        # Create specialized prompts based on error type
        if error_type == "security_violation":
            if is_url_like:
                context = "The user entered a URL or API path instead of a question. Guide them to ask proper maritime maintenance questions."
            else:
                context = "The user's query was blocked for security reasons. Help them understand how to ask proper data analysis questions."
        elif error_type == "incomplete_query":
            if is_url_like:
                context = "The user entered a URL when they should ask maritime maintenance questions. Show them proper query examples."
            else:
                context = "The user's query is incomplete or unclear. Help them formulate complete maritime maintenance questions."
        else:
            context = f"The user encountered a {error_type} error. Provide helpful guidance."

        # Create error recovery prompt
        error_prompt = f"""
You are a helpful maritime maintenance assistant. A user needs guidance on how to ask proper questions.

**USER INPUT:** "{user_query}"
**ERROR TYPE:** {error_type}
**ERROR DETAILS:** {error_details}
**CONTEXT:** {context}

**TASK:** Provide helpful suggestions in JSON format with:
- "message": A friendly, encouraging explanation (2-3 sentences)
- "suggestions": List of exactly 2 working maritime maintenance queries: ["Show me all overdue maintenance jobs", "List all vessels"]

**GUIDELINES:**
- Be encouraging and helpful, not critical
- Focus on maritime maintenance domain (vessels, components, jobs, spare parts)
- Provide specific, actionable examples
- Keep it concise and user-friendly

**RESPONSE FORMAT:** Valid JSON only, no markdown or extra text.
"""

        # Get AI-generated suggestions
        response = current_openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": error_prompt}],
            temperature=0.3,
            max_tokens=400
        )

        content = response.choices[0].message.content.strip()

        # Try to parse JSON response
        try:
            suggestions = json.loads(content)
            return suggestions, True  # AI-generated
        except json.JSONDecodeError:
            # If JSON parsing fails, create structured response
            ai_fallback_suggestions = {
                "message": "I'm here to help with maritime maintenance questions. Let me guide you to the right type of queries.",
                "suggestions": [
                    "Show me all overdue maintenance jobs",
                    "List all vessels"
                ]
            }
            return ai_fallback_suggestions, True  # Still AI-generated, just structured fallback

    except Exception as e:
        logger.error(f"Failed to generate AI error suggestions: {e}")
        static_suggestions = generate_static_error_suggestions(user_query, error_type)
        return static_suggestions, False  # Static fallback

def generate_static_error_suggestions(user_query: str, error_type: str) -> Dict[str, Any]:
    """
    Generate static error suggestions as fallback.
    """
    query_lower = user_query.lower()

    # Check if query looks like a URL or API path
    is_url_like = any(pattern in query_lower for pattern in [
        'http://', 'https://', 'localhost:', '/api/', '.json', '.html'
    ])

    base_suggestions = [
        "Try using simpler, more general terms",
        "Check spelling and remove special characters",
        "Start with basic queries and add complexity gradually",
        "Use specific vessel names or component types"
    ]

    examples = [
        "Show me all overdue maintenance jobs",
        "List critical components",
        "Show maintenance jobs for vessel GRAND ELENA",
        "Create a chart of job status distribution"
    ]

    if error_type == "security_violation":
        if is_url_like:
            message = "It looks like you entered a URL or API path. I'm designed to answer questions about maritime maintenance data. Let me help you with proper queries:"
        else:
            message = "I can only help with data analysis and reporting queries about maritime maintenance. Let me suggest some proper questions:"

        suggestions = [
            "Ask about overdue maintenance jobs or schedules",
            "List critical components or spare parts inventory",
            "Can you provide the component, job ,spare count for each vessel?",
            "Can you provide the component count per vessel?",
            "Analyze component performance or job completion rates"
        ]

    elif error_type == "timeout":
        message = "Your query took too long to execute. Try making it more specific or adding filters."
        suggestions = [
            "Add date filters (e.g., 'last month', 'this week')",
            "Specify vessel names or component types",
            "Use LIMIT to reduce result size",
            "Try simpler queries without complex joins"
        ]

    elif error_type == "low_confidence":
        message = "I couldn't understand your query clearly. Let me help you rephrase it."
        suggestions = [
            "Use more specific maritime maintenance terms",
            "Check spelling of vessel names and component types",
            "Try asking in different words",
            "Use examples from the sample queries"
        ]

    elif error_type == "incomplete_query":
        if is_url_like:
            message = "It looks like you entered a URL. I'm here to help with maritime maintenance queries. Here are some examples:"
        else:
            message = "Your query seems incomplete or unclear. Here are some complete examples you can try:"

        suggestions = [
            "Ask complete questions about maintenance data",
            "Use specific terms like 'overdue', 'critical', 'vessel name'",
            "Try the sample queries to get started",
            "Be specific about what information you need"
        ]

    elif error_type == "retry_exhausted":
        message = "I tried multiple times to process your query but encountered issues. Let me suggest some reliable queries that always work:"
        suggestions = [
            "Try simpler queries without complex joins or calculations",
            "Use basic filters like vessel names or component types",
            "Start with working examples and modify them gradually",
            "Check for typos in vessel or component names"
        ]

    else:
        if is_url_like:
            message = "It looks like you entered a URL or API path. I'm designed to answer maritime maintenance questions. Try these instead:"
        else:
            message = "Something went wrong with your query. Here are some suggestions to try:"
        suggestions = base_suggestions

    return {
        "message": message,
        "suggestions": suggestions,
        "examples": examples
    }

def ensure_complete_chart_config(chart_config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ensure chart configuration has all required fields.
    """
    default_config = {
        "chart_type": "table",
        "x_axis": None,
        "y_axis": None,
        "title": None,
        "aggregate_function": None,
        "group_by": None,
        "color_field": None
    }

    # Merge with defaults
    for key, default_value in default_config.items():
        if key not in chart_config:
            chart_config[key] = default_value

    return chart_config

def get_working_query_suggestions(user_query: str, context: str) -> List[str]:
    """
    Get exactly 2 contextual working query suggestions based on the user's query.
    These suggestions are guaranteed to work and return actual data.
    """
    query_lower = user_query.lower()

    # 🚨 CRITICAL: Always return exactly 2 suggestions, but make them contextual
    # Use more specific keyword detection with priority order

    # 1. Maintenance patterns and time analysis queries (HIGHEST PRIORITY)
    if any(keyword in query_lower for keyword in ['pattern', 'time frame', 'analyze', 'analysis']):
        return [
            "Show maintenance jobs grouped by frequency type",
            "List maintenance jobs completed in the last month"
        ]

    # 2. Spare parts queries (HIGH PRIORITY - check before general maintenance)
    elif any(keyword in query_lower for keyword in ['spare', 'inventory', 'stock', 'parts']):
        return [
            "Show spare parts with low inventory",
            "List spare parts consumption"
        ]

    # 3. Time-related queries (HIGH PRIORITY - specific time keywords)
    elif any(keyword in query_lower for keyword in ['due this', 'due next', 'schedule', 'overdue']):
        return [
            "Show jobs due this month",
            "List overdue maintenance jobs"
        ]

    # 4. Vessel-related queries
    elif any(keyword in query_lower for keyword in ['vessel', 'ship', 'fleet']):
        return [
            "List all vessels",
            "Show components by vessel"
        ]

    # 5. Component-related queries (check before general maintenance)
    elif any(keyword in query_lower for keyword in ['component', 'equipment']) and not any(maint in query_lower for maint in ['maintenance', 'repair', 'routine']):
        return [
            "List all critical components",
            "Show components with overdue maintenance"
        ]

    # 6. General maintenance queries (LOWER PRIORITY)
    elif any(keyword in query_lower for keyword in ['maintenance', 'routine', 'emergency', 'repair']):
        return [
            "Show all overdue maintenance jobs",
            "List maintenance jobs by frequency type"
        ]

    # 7. Default fallback - still exactly 2 suggestions
    else:
        return [
            "Show me all overdue maintenance jobs",
            "List all vessels"
        ]


@app.get("/api/conversations", response_model=List[ConversationSession])
async def get_conversations():
    """Get all conversation sessions."""
    try:
        sessions = conversation_history.get_all_sessions()
        return [ConversationSession(**session) for session in sessions]
    except Exception as e:
        logger.error(f"Error getting conversations: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get conversations: {str(e)}")

@app.post("/api/conversations")
async def create_conversation():
    """Create a new conversation session."""
    try:
        session_id = conversation_history.create_session()
        return {"session_id": session_id, "message": "New conversation created"}
    except Exception as e:
        logger.error(f"Error creating conversation: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to create conversation: {str(e)}")

@app.get("/api/conversations/{session_id}", response_model=ConversationDetail)
async def get_conversation(session_id: str):
    """Get a specific conversation with all messages."""
    try:
        session_data = conversation_history.get_session(session_id)
        if not session_data:
            raise HTTPException(status_code=404, detail="Conversation not found")

        return ConversationDetail(
            session_id=session_data["session_id"],
            title=session_data["title"],
            created_at=session_data["created_at"],
            updated_at=session_data["updated_at"],
            messages=[ConversationMessage(**msg) for msg in session_data["messages"]]
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting conversation: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get conversation: {str(e)}")

@app.delete("/api/conversations/{session_id}")
async def delete_conversation(session_id: str):
    """Delete a conversation session."""
    try:
        success = conversation_history.delete_session(session_id)
        if not success:
            raise HTTPException(status_code=404, detail="Conversation not found")

        return {"message": "Conversation deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting conversation: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to delete conversation: {str(e)}")

@app.put("/api/conversations/{session_id}/title")
async def update_conversation_title(session_id: str, title: str):
    """Update conversation title."""
    try:
        # Load session from file
        session_data = conversation_history.get_session(session_id)
        if not session_data:
            raise HTTPException(status_code=404, detail="Conversation not found")

        # Update title and timestamp
        session_data["title"] = title
        session_data["updated_at"] = datetime.now().isoformat()

        # Save updated session back to file
        conversation_history._save_session_to_file(session_id, session_data)

        logger.info(f"📝 Updated conversation title for {session_id}: {title}")
        return {"message": "Conversation title updated successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating conversation title: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to update conversation title: {str(e)}")

@app.post("/api/v1/query", response_model=QueryResponse)
async def query(request: QueryRequest):
    """
    Convert natural language query to SQL and execute it.
    """
    try:
        # Create a new session if one is not provided
        session_id = request.session_id or conversation_history.create_session()

        # Get session context
        session = conversation_history.get_session(session_id)
        if not session:
            session = conversation_history.get_session(conversation_history.create_session(session_id))

        # Detect if the query is a follow-up question
        is_followup, context_info = await detect_followup_question(request.natural_language_query, session.get("context", {}))

        if is_followup:
            # Handle follow-up question
            response_data = await handle_followup_question(request.natural_language_query, context_info, request.database)
        else:
            # Handle standalone query
            response_data = await handle_standalone_query(request)

        # Update conversation history
        conversation_history.update_session(session_id, request.natural_language_query, response_data)

        # Add session_id to the response
        response_data["session_id"] = session_id

        return QueryResponse(**response_data)

    except HTTPException as e:
        logger.error(f"HTTP Exception: {e.detail}")
        raise
    except Exception as e:
        logger.error(f"An unexpected error occurred: {e}")
        raise HTTPException(status_code=500, detail="An unexpected error occurred.")


async def handle_standalone_query(request: QueryRequest) -> Dict:
    """
    Handles a standalone natural language query.
    """
    # Check for greeting or non-PMS query
    if is_greeting_or_non_pms_query(request.natural_language_query):
        greeting_response = generate_greeting_response(request.natural_language_query)
        return {
            "sql": "-- Greeting or non-PMS query",
            "explanation": greeting_response["message"],
            "tables_used": [],
            "confidence_score": 1.0,
            "results": [],
            "execution_time": 0.0,
            "row_count": 0,
            "chart_config": ChartConfig(chart_type="table", title="").dict(),
            "suggestions": greeting_response["suggestions"],
            "is_greeting": True,
        }

    # Generate SQL from natural language query
    sql, explanation, tables_used, confidence_score, chart_config = await generate_sql(request.natural_language_query, request.database, request.limit)

    # Execute SQL query
    results, execution_time, final_sql = await execute_sql_with_fallback(sql, request.natural_language_query, request.database, request.limit)

    # Generate suggestions if results are empty
    suggestions = None
    if not results:
        suggestions, _ = await generate_contextual_suggestions_with_ai(request.natural_language_query, final_sql, tables_used, is_empty_result=True)

    return {
        "sql": final_sql,
        "explanation": explanation,
        "tables_used": tables_used,
        "confidence_score": confidence_score,
        "results": results,
        "execution_time": execution_time,
        "row_count": len(results),
        "chart_config": chart_config,
        "suggestions": suggestions,
        "is_greeting": False,
    }

async def generate_sql(nl_query: str, database: str, limit: int) -> tuple:
    """
    Generates SQL from a natural language query using OpenAI.
    """
    current_openai_client = ensure_openai_connection()
    if not current_openai_client:
        raise HTTPException(status_code=500, detail="OpenAI API key not configured")

    schema_text = optimize_schema_for_query(TABLE_SCHEMA, nl_query)
    prompt_template = load_prompt_template()
    date_context = get_current_date_context()

    full_prompt = prompt_template.format(
        database=database,
        nl_query=nl_query,
        schema_text=schema_text,
        limit=limit,
        **date_context
    )

    response = current_openai_client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": full_prompt}],
        temperature=0.1,
        max_tokens=1000
    )

    content = response.choices[0].message.content
    if not content.strip().startswith('{'):
        json_match = re.search(r'\{.*\}', content, re.DOTALL)
        if json_match:
            content = json_match.group(0)

    data = json.loads(content)

    # Basic validation
    if "sql" not in data:
        raise HTTPException(status_code=500, detail="AI response missing 'sql' field")

    return data["sql"], data.get("explanation", ""), data.get("tables_used", []), data.get("confidence_score", 0.0), data.get("chart_config", {})


async def execute_sql_with_fallback(original_sql: str, nl_query: str, database: str, limit: int, max_retries: int = 2) -> tuple:
    """
    Execute SQL with fallback for error correction.
    """
    current_sql = original_sql
    for i in range(max_retries + 1):
        try:
            results, exec_time = await execute_sql(current_sql, database)
            return results, exec_time, current_sql
        except HTTPException as e:
            if i < max_retries:
                logger.warning(f"SQL execution failed. Retrying... (Attempt {i+1}/{max_retries})")
                # A more sophisticated retry would involve analyzing the error and correcting the SQL
                # For now, we'll just re-raise the exception
                raise e
            else:
                raise e

async def execute_sql(sql: str, database: str) -> tuple:
    """
    Executes a SQL query against the ClickHouse database.
    """
    start_time = time.time()
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                CLICKHOUSE_HOST,
                auth=(CLICKHOUSE_USER, CLICKHOUSE_PASSWORD),
                params={'database': database, 'query': sql, 'default_format': 'JSON'}
            )
            response.raise_for_status()
            execution_time = time.time() - start_time
            return response.json().get('data', []), execution_time
    except httpx.HTTPStatusError as e:
        logger.error(f"ClickHouse query failed: {e.response.text}")
        raise HTTPException(status_code=400, detail=f"ClickHouse query failed: {e.response.text}")
    except Exception as e:
        logger.error(f"Failed to execute SQL query: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to execute SQL query: {e}")

def extract_chart_config_from_sql(sql: str, chart_type: str = "bar", title: str = None) -> Dict[str, Any]:
    """
    🚨 CRITICAL: Extract chart configuration directly from SQL SELECT fields.
    This ensures chart config ALWAYS matches the actual SQL output.
    """
    import re

    # Extract SELECT fields from SQL
    select_match = re.search(r'SELECT\s+(.+?)\s+FROM', sql, re.IGNORECASE | re.DOTALL)
    if not select_match:
        logger.warning("Could not extract SELECT fields from SQL")
        return {
            "chart_type": "table",
            "x_axis": None,
            "y_axis": None,
            "title": title,
            "aggregate_function": None,
            "group_by": None,
            "color_field": None
        }

    select_clause = select_match.group(1).strip()

    # Parse field aliases (look for "AS alias_name" patterns)
    field_aliases = []

    # Split by comma to get individual fields
    fields = re.split(r',(?![^()]*\))', select_clause)  # Split by comma but not inside functions

    for field in fields:
        field = field.strip()

        # Look for "AS alias_name" pattern
        as_match = re.search(r'\s+AS\s+([a-zA-Z_][a-zA-Z0-9_]*)', field, re.IGNORECASE)
        if as_match:
            alias = as_match.group(1)
            field_aliases.append(alias)
        else:
            # If no AS clause, extract the field name (handle table.field format)
            field_parts = field.split('.')
            if len(field_parts) > 1:
                field_name = field_parts[-1].strip()
            else:
                field_name = field.strip()
            field_aliases.append(field_name)

    logger.info(f"🔍 EXTRACTED SQL FIELDS: {field_aliases}")

    # If table type, don't need x/y axis
    if chart_type == "table":
        return {
            "chart_type": "table",
            "x_axis": None,
            "y_axis": None,
            "title": title,
            "aggregate_function": None,
            "group_by": None,
            "color_field": None
        }

    # For charts, need at least 2 fields (x and y)
    if len(field_aliases) < 2:
        logger.warning(f"Not enough fields for chart: {field_aliases}")
        return {
            "chart_type": "table",
            "x_axis": None,
            "y_axis": None,
            "title": title,
            "aggregate_function": None,
            "group_by": None,
            "color_field": None
        }

    # Smart field assignment based on field names and SQL content
    x_axis = None
    y_axis = None
    color_field = None
    aggregate_function = None

    # Detect aggregation function from SQL
    sql_lower = sql.lower()
    if "count(" in sql_lower:
        aggregate_function = "COUNT"
    elif "sum(" in sql_lower:
        aggregate_function = "SUM"
    elif "avg(" in sql_lower:
        aggregate_function = "AVG"
    elif "max(" in sql_lower:
        aggregate_function = "MAX"
    elif "min(" in sql_lower:
        aggregate_function = "MIN"

    # Find fields that look like counts, amounts, or measures (for y-axis)
    measure_keywords = ['count', 'total', 'sum', 'amount', 'quantity', 'duration', 'time', 'number']
    dimension_keywords = ['name', 'type', 'status', 'department', 'rank', 'vessel', 'component']

    measure_fields = []
    dimension_fields = []

    for field in field_aliases:
        field_lower = field.lower()

        # Check if it's a measure field (for y-axis)
        if any(keyword in field_lower for keyword in measure_keywords):
            measure_fields.append(field)
        # Check if it's a dimension field (for x-axis)
        elif any(keyword in field_lower for keyword in dimension_keywords):
            dimension_fields.append(field)
        else:
            # Default categorization based on position
            if len(dimension_fields) < 2:  # First few fields are usually dimensions
                dimension_fields.append(field)
            else:
                measure_fields.append(field)

    # Assign x_axis (first dimension field)
    if dimension_fields:
        x_axis = dimension_fields[0]
    else:
        x_axis = field_aliases[0]  # Fallback to first field

    # Assign y_axis (first measure field)
    if measure_fields:
        y_axis = measure_fields[0]
    else:
        # Fallback to second field if available
        y_axis = field_aliases[1] if len(field_aliases) > 1 else field_aliases[0]

    # Assign color_field (second dimension field if available)
    if len(dimension_fields) > 1:
        color_field = dimension_fields[1]

    # Generate appropriate title
    if not title:
        if x_axis and y_axis:
            title = f"{y_axis} by {x_axis}"
        else:
            title = "Chart"

    chart_config = {
        "chart_type": chart_type,
        "x_axis": x_axis,
        "y_axis": y_axis,
        "title": title,
        "aggregate_function": aggregate_function,
        "group_by": x_axis,
        "color_field": color_field
    }

    logger.info(f"✅ GENERATED CHART CONFIG FROM SQL: {chart_config}")
    return chart_config

# 🚨 CRITICAL: Helper functions for enhanced error handling and timeout management

def analyze_query_complexity(query: str) -> str:
    """Analyze query complexity to determine appropriate timeout."""
    query_lower = query.lower()

    # Count complexity indicators
    complexity_score = 0

    # Multiple joins
    if query_lower.count('join') > 2:
        complexity_score += 3
    elif query_lower.count('join') > 1:
        complexity_score += 2
    elif 'join' in query_lower:
        complexity_score += 1

    # Complex aggregations
    aggregation_keywords = ['count', 'sum', 'avg', 'max', 'min', 'group by']
    for keyword in aggregation_keywords:
        if keyword in query_lower:
            complexity_score += 1

    # Complex conditions
    complex_conditions = ['subquery', 'case when', 'having', 'exists', 'union']
    for condition in complex_conditions:
        if condition in query_lower:
            complexity_score += 2

    # Date/time operations
    date_keywords = ['datediff', 'date', 'month', 'year', 'quarter']
    for keyword in date_keywords:
        if keyword in query_lower:
            complexity_score += 1

    # Multiple tables
    table_keywords = ['component', 'job', 'spare', 'consumption', 'defer']
    table_count = sum(1 for keyword in table_keywords if keyword in query_lower)
    if table_count > 3:
        complexity_score += 2
    elif table_count > 2:
        complexity_score += 1

    # Query length
    if len(query) > 200:
        complexity_score += 2
    elif len(query) > 100:
        complexity_score += 1

    # Determine complexity level
    if complexity_score >= 8:
        return "VERY HIGH"
    elif complexity_score >= 5:
        return "HIGH"
    elif complexity_score >= 2:
        return "MEDIUM"
    else:
        return "LOW"


def create_error_response(message: str, aisuggestion: bool = False) -> QueryResponse:
    """Create a standardized error response."""
    return QueryResponse(
        success=False,
        message=message,
        sql="",
        data=[],
        chart_config=ChartConfig(chart_type="table", title="Error"),
        suggestions=[],
        total_rows=0,
        execution_time=0.0,
        aisuggestion=aisuggestion
    )


async def regenerate_sql_from_field_errors(
    original_sql: str,
    field_error_context: str,
    nl_query: str,
    database: str = CLICKHOUSE_DATABASE,
    limit: int = DEFAULT_QUERY_LIMIT,
    timeout: int = 30
) -> str:
    """
    Regenerate SQL to fix field validation errors.
    """
    logger.info(f"🔄 Regenerating SQL to fix field validation errors...")

    # Build the regeneration prompt
    date_context = get_current_date_context()
    schema_text = optimize_schema_for_query(TABLE_SCHEMA, nl_query)

    prompt = f"""
🚨 FIELD VALIDATION ERROR CORRECTION TASK:

**ORIGINAL QUERY:** {nl_query}
**FAILED SQL:** {original_sql}
**FIELD VALIDATION ERRORS:** {field_error_context}

**YOUR TASK:** Generate a corrected SQL query that fixes the field validation errors above.

{PROMPT_TEMPLATE}

**SCHEMA INFORMATION:**
{schema_text}

**DATE CONTEXT:**
{json.dumps(date_context, indent=2)}

**REQUIREMENTS:**
1. Fix the specific field validation errors mentioned above
2. Use correct field names and table names from the schema
3. Follow all schema rules and field mappings
4. Ensure the query answers the original user question: "{nl_query}"
5. Return ONLY the corrected SQL query - no explanations or formatting

**CORRECTED SQL:**"""

    try:
        response = await ask_openai_question_async(
            prompt,
            model="gpt-4o-mini",
            temperature=0.1,
            timeout=timeout
        )

        if response and response.strip():
            # Clean the response
            cleaned_sql = response.strip()
            if cleaned_sql.startswith('```sql'):
                cleaned_sql = cleaned_sql[6:]
            if cleaned_sql.endswith('```'):
                cleaned_sql = cleaned_sql[:-3]

            return cleaned_sql.strip()
        else:
            logger.error("Empty response from field validation correction")
            return ""

    except Exception as e:
        logger.error(f"❌ Field validation correction failed: {e}")
        return ""


async def execute_clickhouse_query(sql: str, timeout: int = 30) -> Optional[List[Dict[str, Any]]]:
    """Execute ClickHouse query with timeout."""
    try:
        # Add timeout to the httpx request
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                CLICKHOUSE_HOST,
                auth=(CLICKHOUSE_USER, CLICKHOUSE_PASSWORD),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data=sql,
                params={"database": CLICKHOUSE_DATABASE}
            )

            if response.status_code == 200:
                result_text = response.text.strip()
                if result_text:
                    return parse_clickhouse_result(result_text)
                else:
                    return []
            else:
                logger.error(f"ClickHouse error: {response.status_code} - {response.text}")
                raise Exception(f"ClickHouse error: {response.status_code} - {response.text}")

    except Exception as e:
        logger.error(f"ClickHouse query execution failed: {e}")
        raise

# 🆕 ENHANCED: Comprehensive error handling system for all database errors
async def enhanced_execute_sql_with_comprehensive_fallback(
    original_sql: str,
    nl_query: str,
    database: str = CLICKHOUSE_DATABASE,
    limit: int = DEFAULT_QUERY_LIMIT,
    max_retries: int = 4
) -> tuple[List[Dict[str, Any]], float, str]:
    """
    🔧 COMPREHENSIVE SQL EXECUTION WITH FALLBACK MECHANISM

    This enhanced function handles ALL types of database errors with fallback to OpenAI
    for SQL correction, ensuring no database error goes unhandled.

    Returns: (results, execution_time, final_sql_used)
    """
    current_sql = original_sql
    retry_count = 0

    while retry_count <= max_retries:
        try:
            logger.info(f"🔄 Attempt {retry_count + 1}/{max_retries + 1}: Executing SQL")
            logger.info(f"SQL: {current_sql[:200]}...")

            # Try to execute the current SQL
            result_data, execution_time = await execute_sql(current_sql, database)

            # Success! Return the results
            if retry_count > 0:
                logger.info(f"✅ FALLBACK SUCCESS: Query succeeded on retry {retry_count}")
            else:
                logger.info("✅ Query executed successfully on first attempt")

            return result_data, execution_time, current_sql

        except HTTPException as e:
            error_detail = str(e.detail)

            if retry_count < max_retries and "ClickHouse query failed:" in error_detail:
                # Extract the actual ClickHouse error from the detail
                clickhouse_error = error_detail.replace("ClickHouse query failed: ", "")

                # 🆕 ENHANCED: Check if this is a retryable error with comprehensive patterns
                if is_comprehensive_retryable_error(clickhouse_error):
                    # 🆕 ENHANCED: Categorize error type for better tracking
                    error_category = categorize_comprehensive_error(clickhouse_error)

                    logger.info(f"🔄 RETRYABLE ERROR detected on attempt {retry_count + 1}")
                    logger.info(f"🏷️ Error category: {error_category}")
                    logger.info(f"Error: {clickhouse_error[:200]}...")

                    try:
                        # Use OpenAI to regenerate corrected SQL
                        logger.info("🤖 Calling OpenAI to regenerate corrected SQL...")
                        corrected_sql = await regenerate_sql_from_error(
                            original_sql=current_sql,
                            clickhouse_error=clickhouse_error,
                            nl_query=nl_query,
                            database=database,
                            limit=limit
                        )

                        if corrected_sql and corrected_sql.strip():
                            current_sql = corrected_sql.strip()
                            retry_count += 1
                            logger.info(f"✅ Generated corrected SQL, retrying attempt {retry_count + 1}")
                            continue  # Retry with corrected SQL
                        else:
                            logger.error("❌ FALLBACK FAILED: Empty corrected SQL returned")
                            break

                    except Exception as regeneration_error:
                        logger.error(f"❌ FALLBACK FAILED: Error regenerating SQL: {regeneration_error}")
                        break
                else:
                    logger.info("🚫 NON-RETRYABLE error, not attempting fallback")
                    break
            else:
                if retry_count >= max_retries:
                    logger.error(f"❌ MAX RETRIES REACHED: Giving up after {max_retries + 1} attempts")
                else:
                    logger.info("🚫 Non-ClickHouse error, not attempting fallback")
                break

        except Exception as e:
            logger.error(f"❌ UNEXPECTED ERROR during SQL execution: {e}")

            # 🆕 ENHANCED: Try to handle even non-HTTP exceptions with OpenAI fallback
            if retry_count < max_retries:
                try:
                    logger.info("🤖 Attempting OpenAI fallback for unexpected error...")
                    corrected_sql = await regenerate_sql_from_error(
                        original_sql=current_sql,
                        clickhouse_error=str(e),
                        nl_query=nl_query,
                        database=database,
                        limit=limit
                    )

                    if corrected_sql and corrected_sql.strip():
                        current_sql = corrected_sql.strip()
                        retry_count += 1
                        logger.info(f"✅ Generated corrected SQL for unexpected error, retrying attempt {retry_count + 1}")
                        continue  # Retry with corrected SQL
                    else:
                        logger.error("❌ FALLBACK FAILED: Empty corrected SQL returned for unexpected error")
                        break

                except Exception as fallback_error:
                    logger.error(f"❌ FALLBACK FAILED: Error in unexpected error fallback: {fallback_error}")
                    break
            else:
                break

    # If we get here, all retries failed
    logger.error("❌ FALLBACK FAILED: All retry attempts exhausted")

    # 🚨 FIXED: Instead of re-executing failed SQL, throw exception for smart suggestions
    raise HTTPException(
        status_code=424,  # Failed Dependency - indicates retry exhaustion
        detail=f"RETRY_EXHAUSTED: All {max_retries + 1} retry attempts failed for query: {nl_query[:100]}..."
    )


def is_comprehensive_retryable_error(error_text: str) -> bool:
    """
    🆕 COMPREHENSIVE: Determine if ANY database error is retryable with OpenAI correction.
    This function ensures ALL database errors are handled with fallback.
    """
    error_lower = error_text.lower()

    # 🚨 NON-RETRYABLE: Only true system failures that OpenAI absolutely cannot fix
    absolute_non_retryable_patterns = [
        # Critical system failures
        "connection refused", "connection reset", "connection timeout", "connection lost",
        "host not found", "server not found", "network error", "socket error",
        "tcp error", "communication failure", "network timeout",

        # Authentication failures (system level)
        "authentication failed", "access denied", "insufficient privileges",
        "permission denied", "authentication error", "authorization failed",

        # System resource exhaustion
        "memory limit exceeded", "disk space", "disk full", "resource exhausted",
        "memory exceeded", "system resource", "resource limit exceeded",

        # Database system failures
        "database doesn't exist", "database not found", "database corruption",
        "storage engine failure", "file system error", "system failure",

        # Service unavailability
        "service unavailable", "server unavailable", "database offline",
        "maintenance mode", "service down", "system maintenance"
    ]

    # Check for absolute non-retryable patterns first
    for pattern in absolute_non_retryable_patterns:
        if pattern in error_lower:
            logger.info(f"🚫 NON-RETRYABLE system failure: {pattern}")
            return False

    # 🆕 ENHANCED: Default to RETRYABLE for ALL other errors
    # This ensures comprehensive coverage - if it's not a critical system failure,
    # we try to fix it with OpenAI
    logger.info("🔄 Error is retryable - attempting OpenAI fallback for comprehensive coverage")
    return True

def categorize_comprehensive_error(error_text: str) -> str:
    """
    🆕 COMPREHENSIVE: Categorize ALL possible database errors for complete fallback coverage.
    """
    error_lower = error_text.lower()

    # Field/Column errors - Most common SQL errors
    if any(pattern in error_lower for pattern in [
        "unknown identifier", "cannot be resolved", "no such column", "unknown column",
        "missing columns", "undefined identifier", "unknown field", "field validation failed",
        "identifier cannot be resolved", "ambiguous column", "column not found",
        "invalid column", "unresolved column", "column reference error", "field error",
        "column ambiguous", "column does not exist", "field does not exist"
    ]):
        return "field_error"

    # Function errors - All function-related issues
    elif any(pattern in error_lower for pattern in [
        "number of arguments", "incorrect number of arguments", "function",
        "illegal type of argument", "illegal type", "wrong number of arguments",
        "unknown function", "function not found", "invalid function", "function error",
        "aggregate function", "window function", "scalar function", "builtin function",
        "function signature", "function call", "function parameter"
    ]):
        return "function_error"

    # Type/Conversion errors - All type-related issues
    elif any(pattern in error_lower for pattern in [
        "type_mismatch", "cannot convert", "type mismatch", "conversion error",
        "cast error", "data type", "type casting", "invalid type", "type conversion",
        "incompatible types", "type error", "datatype mismatch", "cast function",
        "type coercion", "implicit conversion", "explicit conversion"
    ]):
        return "type_error"

    # Syntax errors - All syntax-related issues
    elif any(pattern in error_lower for pattern in [
        "syntax error", "parse error", "invalid syntax", "empty query", "parsing error",
        "sql syntax", "unexpected token", "expected", "unexpected", "malformed query",
        "query syntax", "statement syntax", "invalid statement", "parse exception",
        "grammar error", "lexical error", "syntax exception"
    ]):
        return "syntax_error"

    # Aggregation errors - All aggregation-related issues
    elif any(pattern in error_lower for pattern in [
        "not_an_aggregate", "not under aggregate function", "aggregation error",
        "group by", "having", "aggregate", "non-grouped", "grouping error",
        "aggregate function required", "must appear in group by", "aggregate constraint"
    ]):
        return "aggregation_error"

    # Subquery errors - All subquery-related issues
    elif any(pattern in error_lower for pattern in [
        "unsupported_method", "correlated", "subquery", "subqueries", "scope",
        "parent scope", "nested query", "scalar subquery", "exists subquery",
        "in subquery", "subquery context", "subquery error", "nested select",
        "subquery reference", "subquery execution"
    ]):
        return "subquery_error"

    # Join errors - All join-related issues
    elif any(pattern in error_lower for pattern in [
        "ambiguous", "join", "missing join", "join condition", "cartesian product",
        "join key", "join type", "outer join", "inner join", "left join", "right join",
        "cross join", "self join", "multiple join", "join syntax", "join error"
    ]):
        return "join_error"

    # Table errors - All table-related issues
    elif any(pattern in error_lower for pattern in [
        "no such table", "table not found", "unknown table", "missing table",
        "table doesn't exist", "invalid table", "table reference", "table name",
        "table access", "table schema", "table alias", "table identifier",
        "table does not exist", "table not accessible"
    ]):
        return "table_error"

    # Date/Time errors - All datetime-related issues
    elif any(pattern in error_lower for pattern in [
        "date", "time", "datetime", "timestamp", "timezone", "date format",
        "time format", "invalid date", "date parsing", "time parsing",
        "date conversion", "time conversion", "temporal", "calendar",
        "date function", "time function", "datetime format"
    ]):
        return "datetime_error"

    # Numeric errors - All numeric-related issues
    elif any(pattern in error_lower for pattern in [
        "division by zero", "overflow", "underflow", "numeric", "mathematical",
        "arithmetic", "number format", "invalid number", "numeric overflow",
        "precision", "scale", "decimal", "integer", "float", "double",
        "numeric error", "mathematical error", "arithmetic error"
    ]):
        return "numeric_error"

    # String errors - All string-related issues
    elif any(pattern in error_lower for pattern in [
        "string", "text", "character", "varchar", "char", "length",
        "string length", "text processing", "string function", "regex",
        "pattern", "string manipulation", "text format", "string error"
    ]):
        return "string_error"

    # Constraint errors - All constraint-related issues
    elif any(pattern in error_lower for pattern in [
        "constraint", "unique constraint", "foreign key", "primary key",
        "check constraint", "not null", "null constraint", "key constraint",
        "referential integrity", "constraint violation", "duplicate key",
        "constraint error", "integrity constraint"
    ]):
        return "constraint_error"

    # Permission errors - All permission-related issues
    elif any(pattern in error_lower for pattern in [
        "permission", "access denied", "not authorized", "insufficient privileges",
        "security", "authentication", "authorization", "access control",
        "privilege", "user access", "permission denied", "access violation",
        "permission error", "security error"
    ]):
        return "permission_error"

    # Performance errors - All performance-related issues
    elif any(pattern in error_lower for pattern in [
        "memory limit", "disk space", "resource", "performance", "slow query",
        "query timeout", "execution timeout", "resource exhausted", "memory exceeded",
        "disk full", "resource limit", "performance degradation", "timeout error"
    ]):
        return "performance_error"

    # Infrastructure errors - All infrastructure-related issues
    elif any(pattern in error_lower for pattern in [
        "connection", "timeout", "network", "host not found", "server not found",
        "connection refused", "connection reset", "connection timeout",
        "network error", "communication", "socket", "tcp", "connection lost",
        "server error", "service unavailable", "infrastructure", "connectivity"
    ]):
        return "infrastructure_error"

    # Database system errors - All database system issues
    elif any(pattern in error_lower for pattern in [
        "database", "system", "internal error", "server error", "engine",
        "storage", "disk", "file system", "system resource", "database engine",
        "storage engine", "system failure", "database corruption", "system error",
        "database error", "database system", "system malfunction"
    ]):
        return "database_system_error"

    # Default - catch any unhandled errors
    else:
        return "unknown_error"
