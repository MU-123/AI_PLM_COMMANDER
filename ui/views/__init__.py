"""SupportPilot workspace navigation."""

VIEWS = {
    "Overview": "overview",
    "Incident Management": "incident_management",
    "AI Investigation": "ai_investigation",
    "Resolution Center": "resolution_center",
    "Integrations & MCP": "integrations_mcp",
    "Analytics": "analytics",
    "Settings": "settings",
}

SECTION_SUBVIEWS = {
    "Overview": ["Operations Overview"],
    "Incident Management": ["Incident Queue", "Incident Preview"],
    "AI Investigation": [
        "Agent Execution Timeline",
        "Log Analysis",
        "Knowledge RAG",
        "Root Cause",
        "Recommendations",
        "RCA Report",
    ],
    "Resolution Center": [
        "Human Approval",
        "Automation",
        "Verification",
        "ServiceNow Update",
        "RCA Report",
    ],
    "Integrations & MCP": ["MCP Operations"],
    "Analytics": ["Performance Analytics"],
    "Settings": ["Application Settings"],
}

PAGE_ALIASES = {
    "Dashboards / Home": ("Overview", "Operations Overview"),
    "ServiceNow (Mock)": ("Incident Management", "Incident Queue"),
    "Incident Details": ("Incident Management", "Incident Preview"),
    "Live Execution Timeline": ("AI Investigation", "Agent Execution Timeline"),
    "Log Viewer": ("AI Investigation", "Log Analysis"),
    "Knowledge Retrieval": ("AI Investigation", "Knowledge RAG"),
    "Root Cause Analysis": ("AI Investigation", "Root Cause"),
    "Recommendations": ("AI Investigation", "Recommendations"),
    "Human Approval": ("Resolution Center", "Human Approval"),
    "Automation Status": ("Resolution Center", "Automation"),
    "Incident Verification": ("Resolution Center", "Verification"),
    "ServiceNow Update": ("Resolution Center", "ServiceNow Update"),
    "RCA Report": ("Resolution Center", "RCA Report"),
    "MCP Operations": ("Integrations & MCP", "MCP Operations"),
    "Analytics": ("Analytics", "Performance Analytics"),
}
