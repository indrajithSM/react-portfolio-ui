# Text-to-SQL Query Builder

This project is an API service that converts natural language queries into SQL, with a focus on marine-industry data (PMS, Safety modules). It uses an OpenAPI-compliant interface powered by FastAPI.

## Core Features

*   **Natural Language to SQL Conversion:** Translates plain English queries into valid SQL.
*   **Query Classification:** Categorizes queries (e.g., PMS, Safety) to apply specific business logic.
*   **Metadata-Driven Field Mapping:** Uses a `metadata.yml` file to map database fields to human-readable names and aliases.
*   **Error Handling & Validation:** (Future) Will validate SQL queries before execution.
*   **Logging:** Records all incoming requests and generated SQL for analytics and debugging.

## Getting Started

Follow these instructions to get a local copy up and running.

### Prerequisites

*   Python 3.8+
*   pip

### Installation

1.  Clone the repository:
    ```sh
    git clone <repository_url>
    ```
2.  Navigate to the project directory:
    ```sh
    cd <project_directory>
    ```
3.  Install the required Python packages:
    ```sh
    pip install -r requirements.txt
    ```

### Running the Application

To start the FastAPI server, run the following command from the project root:

```sh
uvicorn app.main:app --reload
```

The server will be available at `http://127.0.0.1:8000`.

## API Usage

You can send a POST request to the `/v1/query` endpoint to translate a query.

### Example using cURL

```sh
curl -X POST "http://127.0.0.1:8000/v1/query" \
-H "Content-Type: application/json" \
-d '{
  "query": "Show me all maintenance tasks scheduled for next week on Vessel A."
}'
```

### Expected Response

```json
{
  "natural_language_query": "Show me all maintenance tasks scheduled for next week on Vessel A.",
  "sql_query": "SELECT * FROM pms_tasks INNER JOIN vessel_master ON pms_tasks.vessel_id = vessel_master.id INNER JOIN schedule ON pms_tasks.schedule_id = schedule.id WHERE vessel_master.name = 'Vessel A' AND schedule.due_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL 7 DAY);"
}
```
