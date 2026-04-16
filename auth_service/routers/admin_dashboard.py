"""
Admin Dashboard UI Pages

DataTables.js-based admin interface for model and policy management.
API-first architecture - all data loaded via AJAX from REST APIs.
"""

import logging
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse

from auth_service.models import UserSession
from auth_service.dependencies import require_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/dashboard", tags=["admin-dashboard-ui"])


# ============================================================================
# Dashboard Home
# ============================================================================

@router.get("", response_class=HTMLResponse)
async def admin_dashboard_home(
    request: Request,
    user: UserSession = Depends(require_admin)
):
    """Admin dashboard home page with navigation cards"""

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Admin Dashboard - LLM Gateway</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            * {{ margin: 0; padding: 0; box-sizing: border-box; }}
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                min-height: 100vh;
                padding: 20px;
            }}
            .container {{
                max-width: 1200px;
                margin: 0 auto;
            }}
            .header {{
                background: white;
                padding: 30px;
                border-radius: 12px;
                margin-bottom: 30px;
                box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
            }}
            .header h1 {{
                color: #333;
                margin-bottom: 10px;
                font-size: 32px;
            }}
            .header p {{
                color: #666;
                font-size: 16px;
            }}
            .cards-grid {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
                gap: 20px;
                margin-bottom: 30px;
            }}
            .card {{
                background: white;
                padding: 30px;
                border-radius: 12px;
                box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
                transition: transform 0.2s, box-shadow 0.2s;
                cursor: pointer;
                text-decoration: none;
                color: inherit;
                display: block;
            }}
            .card:hover {{
                transform: translateY(-4px);
                box-shadow: 0 8px 12px rgba(0, 0, 0, 0.15);
            }}
            .card-icon {{
                font-size: 48px;
                margin-bottom: 15px;
            }}
            .card-title {{
                font-size: 20px;
                font-weight: 600;
                color: #333;
                margin-bottom: 10px;
            }}
            .card-description {{
                color: #666;
                font-size: 14px;
                line-height: 1.6;
            }}
            .card-badge {{
                display: inline-block;
                padding: 4px 12px;
                border-radius: 12px;
                font-size: 12px;
                font-weight: 600;
                margin-top: 10px;
            }}
            .badge-primary {{ background: #e3f2fd; color: #1976d2; }}
            .badge-success {{ background: #e8f5e9; color: #388e3c; }}
            .badge-warning {{ background: #fff3e0; color: #f57c00; }}
            .badge-danger {{ background: #ffebee; color: #d32f2f; }}
            .user-info {{
                background: white;
                padding: 20px;
                border-radius: 12px;
                box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
                font-size: 14px;
                color: #666;
            }}
            .user-info strong {{
                color: #333;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>🚀 Admin Dashboard</h1>
                <p>Manage LLM models, policies, teams, and system configuration</p>
            </div>

            <div class="cards-grid">
                <a href="/admin/dashboard/models" class="card">
                    <div class="card-icon">🤖</div>
                    <div class="card-title">Model Management</div>
                    <div class="card-description">
                        Add, edit, and manage LLM models from multiple providers.
                        Configure pricing, tokens, and features.
                    </div>
                    <span class="card-badge badge-primary">CRUD Operations</span>
                </a>

                <a href="/admin/dashboard/policies" class="card">
                    <div class="card-icon">📋</div>
                    <div class="card-title">Usage Policies</div>
                    <div class="card-description">
                        Configure rate limits, cost controls, and model transformation policies.
                        Manage daily/monthly quotas.
                    </div>
                    <span class="card-badge badge-success">Rate Limiting</span>
                </a>

                <a href="/admin/teams" class="card">
                    <div class="card-icon">👥</div>
                    <div class="card-title">Team Management</div>
                    <div class="card-description">
                        Create and manage teams with hierarchical policies.
                        Configure allowed models and permissions.
                    </div>
                    <span class="card-badge badge-warning">Existing Feature</span>
                </a>

                <a href="/admin/policies-ui" class="card">
                    <div class="card-icon">⚙️</div>
                    <div class="card-title">Policy Editor</div>
                    <div class="card-description">
                        Advanced policy configuration with model transformation chains,
                        PEAK detection, and budget controls.
                    </div>
                    <span class="card-badge badge-danger">Advanced</span>
                </a>
            </div>

            <div class="user-info">
                <strong>Logged in as:</strong> {user.user_id} ({user.role})<br>
                <strong>Group:</strong> {user.group_name or 'N/A'}<br>
                <a href="/dashboard" style="color: #1976d2; text-decoration: none; margin-top: 10px; display: inline-block;">
                    ← Back to User Dashboard
                </a>
            </div>
        </div>
    </body>
    </html>
    """)


# ============================================================================
# Models Management Page (DataTables)
# ============================================================================

@router.get("/models", response_class=HTMLResponse)
async def admin_models_page(
    request: Request,
    user: UserSession = Depends(require_admin)
):
    """Admin models management page with DataTables grid"""

    return HTMLResponse("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Model Management - LLM Gateway</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">

        <!-- jQuery 3.7.0 -->
        <script src="https://code.jquery.com/jquery-3.7.0.min.js"></script>

        <!-- DataTables 1.13.7 CSS -->
        <link rel="stylesheet" href="https://cdn.datatables.net/1.13.7/css/jquery.dataTables.min.css">

        <!-- DataTables 1.13.7 JS -->
        <script src="https://cdn.datatables.net/1.13.7/js/jquery.dataTables.min.js"></script>

        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body {
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
                background: #f5f5f5;
                padding: 20px;
            }
            .container {
                max-width: 1600px;
                margin: 0 auto;
                background: white;
                padding: 30px;
                border-radius: 8px;
                box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
            }
            .header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 30px;
                padding-bottom: 20px;
                border-bottom: 2px solid #f0f0f0;
            }
            h1 {
                color: #333;
                font-size: 28px;
            }
            .btn {
                padding: 10px 20px;
                background: #1976d2;
                color: white;
                border: none;
                border-radius: 5px;
                cursor: pointer;
                font-size: 14px;
                text-decoration: none;
                display: inline-block;
                transition: background 0.2s;
            }
            .btn:hover {
                background: #1565c0;
            }
            .btn-success {
                background: #4caf50;
            }
            .btn-success:hover {
                background: #45a049;
            }
            .btn-danger {
                background: #f44336;
            }
            .btn-danger:hover {
                background: #da190b;
            }
            .btn-small {
                padding: 5px 10px;
                font-size: 12px;
                margin: 2px;
            }

            /* DataTables customization */
            .dataTables_wrapper {
                padding: 20px 0;
            }
            table.dataTable {
                font-size: 14px;
            }
            table.dataTable thead th {
                background: #f8f9fa;
                font-weight: 600;
                border-bottom: 2px solid #dee2e6;
            }
            table.dataTable tbody tr:hover {
                background: #f5f5f5 !important;
            }

            /* Badge styles */
            .badge {
                display: inline-block;
                padding: 4px 8px;
                border-radius: 12px;
                font-size: 11px;
                font-weight: 600;
            }
            .badge-active {
                background: #e8f5e9;
                color: #2e7d32;
            }
            .badge-inactive {
                background: #ffebee;
                color: #c62828;
            }
            .badge-provider {
                background: #e3f2fd;
                color: #1976d2;
            }

            /* Modal styles */
            .modal {
                display: none;
                position: fixed;
                z-index: 1000;
                left: 0;
                top: 0;
                width: 100%;
                height: 100%;
                background-color: rgba(0, 0, 0, 0.5);
            }
            .modal-content {
                background-color: white;
                margin: 5% auto;
                padding: 30px;
                border-radius: 8px;
                width: 90%;
                max-width: 600px;
                max-height: 80vh;
                overflow-y: auto;
            }
            .modal-header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 20px;
                padding-bottom: 15px;
                border-bottom: 2px solid #f0f0f0;
            }
            .modal-header h2 {
                color: #333;
                font-size: 24px;
            }
            .close {
                font-size: 28px;
                font-weight: bold;
                color: #aaa;
                cursor: pointer;
            }
            .close:hover {
                color: #000;
            }
            .form-group {
                margin-bottom: 20px;
            }
            .form-group label {
                display: block;
                margin-bottom: 5px;
                font-weight: 600;
                color: #333;
                font-size: 14px;
            }
            .form-group input,
            .form-group select {
                width: 100%;
                padding: 10px;
                border: 1px solid #ddd;
                border-radius: 4px;
                font-size: 14px;
            }
            .form-group input:focus,
            .form-group select:focus {
                outline: none;
                border-color: #1976d2;
            }
            .form-group small {
                color: #666;
                font-size: 12px;
                display: block;
                margin-top: 5px;
            }
            .checkbox-group {
                display: flex;
                gap: 20px;
                flex-wrap: wrap;
            }
            .checkbox-group label {
                display: flex;
                align-items: center;
                gap: 5px;
                font-weight: normal;
            }
            .checkbox-group input[type="checkbox"] {
                width: auto;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>🤖 Model Management</h1>
                <div>
                    <button class="btn btn-success" onclick="openCreateModal()">
                        ➕ Add New Model
                    </button>
                    <a href="/admin/dashboard" class="btn">← Back</a>
                </div>
            </div>

            <table id="modelsTable" class="display" style="width:100%">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>Model Name</th>
                        <th>Provider</th>
                        <th>LiteLLM ID</th>
                        <th>Max Tokens</th>
                        <th>Cost (in/out)</th>
                        <th>Features</th>
                        <th>Status</th>
                        <th>Actions</th>
                    </tr>
                </thead>
            </table>
        </div>

        <!-- Create/Edit Modal -->
        <div id="modelModal" class="modal">
            <div class="modal-content">
                <div class="modal-header">
                    <h2 id="modalTitle">Add New Model</h2>
                    <span class="close" onclick="closeModal()">&times;</span>
                </div>
                <form id="modelForm">
                    <input type="hidden" id="model_id">

                    <div class="form-group">
                        <label>Model Name *</label>
                        <input type="text" id="model_name" required>
                        <small>e.g., gpt-4o, claude-opus-4</small>
                    </div>

                    <div class="form-group">
                        <label>Provider *</label>
                        <select id="provider" required>
                            <option value="">Select provider...</option>
                            <option value="anthropic">Anthropic</option>
                            <option value="openai">OpenAI</option>
                            <option value="google">Google</option>
                            <option value="ollama">Ollama (Local)</option>
                            <option value="deepseek">DeepSeek</option>
                        </select>
                    </div>

                    <div class="form-group">
                        <label>LiteLLM Model ID *</label>
                        <input type="text" id="litellm_model" required>
                        <small>e.g., openai/gpt-4o, anthropic/claude-opus-4</small>
                    </div>

                    <div class="form-group">
                        <label>API Base URL</label>
                        <input type="text" id="api_base">
                        <small>Optional. For self-hosted endpoints.</small>
                    </div>

                    <div class="form-group">
                        <label>API Key Environment Variable</label>
                        <input type="text" id="api_key_env">
                        <small>e.g., OPENAI_API_KEY</small>
                    </div>

                    <div class="form-group">
                        <label>Max Tokens *</label>
                        <input type="number" id="max_tokens" value="128000" required>
                    </div>

                    <div class="form-group">
                        <label>Max Output Tokens</label>
                        <input type="number" id="max_output_tokens">
                        <small>Optional. Leave empty to use max_tokens/2</small>
                    </div>

                    <div class="form-group">
                        <label>Input Cost (USD per token) *</label>
                        <input type="number" id="input_cost_per_token" step="0.0000001" value="0.000003" required>
                    </div>

                    <div class="form-group">
                        <label>Output Cost (USD per token) *</label>
                        <input type="number" id="output_cost_per_token" step="0.0000001" value="0.000015" required>
                    </div>

                    <div class="form-group">
                        <label>Features</label>
                        <div class="checkbox-group">
                            <label>
                                <input type="checkbox" id="supports_function_calling">
                                Function Calling
                            </label>
                            <label>
                                <input type="checkbox" id="supports_vision">
                                Vision/Image
                            </label>
                            <label>
                                <input type="checkbox" id="supports_streaming" checked>
                                Streaming
                            </label>
                            <label>
                                <input type="checkbox" id="api_key_required" checked>
                                Requires API Key
                            </label>
                            <label>
                                <input type="checkbox" id="is_active" checked>
                                Active
                            </label>
                        </div>
                    </div>

                    <div class="form-group">
                        <label>Description</label>
                        <input type="text" id="description">
                    </div>

                    <div style="margin-top: 30px; display: flex; gap: 10px; justify-content: flex-end;">
                        <button type="button" class="btn" onclick="closeModal()">Cancel</button>
                        <button type="submit" class="btn btn-success">Save Model</button>
                    </div>
                </form>
            </div>
        </div>

        <script>
            let table;

            $(document).ready(function() {
                // Initialize DataTables
                table = $('#modelsTable').DataTable({
                    ajax: {
                        url: '/api/v1/admin/models',
                        dataSrc: ''
                    },
                    columns: [
                        { data: 'id' },
                        { data: 'model_name' },
                        {
                            data: 'provider',
                            render: function(data) {
                                return `<span class="badge badge-provider">${data}</span>`;
                            }
                        },
                        { data: 'litellm_model' },
                        {
                            data: 'max_tokens',
                            render: function(data) {
                                return data.toLocaleString();
                            }
                        },
                        {
                            data: null,
                            render: function(row) {
                                return `$${row.input_cost_per_token.toFixed(7)} / $${row.output_cost_per_token.toFixed(7)}`;
                            }
                        },
                        {
                            data: null,
                            render: function(row) {
                                let features = [];
                                if (row.supports_function_calling) features.push('Fn');
                                if (row.supports_vision) features.push('Vision');
                                if (row.supports_streaming) features.push('Stream');
                                return features.join(', ') || 'None';
                            }
                        },
                        {
                            data: 'is_active',
                            render: function(data) {
                                return data
                                    ? '<span class="badge badge-active">Active</span>'
                                    : '<span class="badge badge-inactive">Inactive</span>';
                            }
                        },
                        {
                            data: null,
                            orderable: false,
                            render: function(row) {
                                return `
                                    <button class="btn btn-small" onclick="editModel(${row.id})">Edit</button>
                                    <button class="btn btn-small btn-${row.is_active ? 'danger' : 'success'}"
                                            onclick="toggleModel(${row.id})">
                                        ${row.is_active ? 'Disable' : 'Enable'}
                                    </button>
                                    <button class="btn btn-small btn-danger" onclick="deleteModel(${row.id})">Delete</button>
                                `;
                            }
                        }
                    ],
                    pageLength: 25,
                    order: [[2, 'asc'], [1, 'asc']], // Sort by provider, then model name
                    language: {
                        search: "Search models:",
                        lengthMenu: "Show _MENU_ models per page"
                    }
                });

                // Form submit handler
                $('#modelForm').on('submit', function(e) {
                    e.preventDefault();
                    saveModel();
                });
            });

            function openCreateModal() {
                document.getElementById('modalTitle').textContent = 'Add New Model';
                document.getElementById('modelForm').reset();
                document.getElementById('model_id').value = '';
                document.getElementById('supports_streaming').checked = true;
                document.getElementById('api_key_required').checked = true;
                document.getElementById('is_active').checked = true;
                document.getElementById('modelModal').style.display = 'block';
            }

            function closeModal() {
                document.getElementById('modelModal').style.display = 'none';
            }

            async function editModel(modelId) {
                try {
                    const response = await fetch(`/api/v1/admin/models/${modelId}`);
                    if (!response.ok) throw new Error('Failed to fetch model');

                    const model = await response.json();

                    // Populate form
                    document.getElementById('modalTitle').textContent = 'Edit Model';
                    document.getElementById('model_id').value = model.id;
                    document.getElementById('model_name').value = model.model_name;
                    document.getElementById('provider').value = model.provider;
                    document.getElementById('litellm_model').value = model.litellm_model;
                    document.getElementById('api_base').value = model.api_base || '';
                    document.getElementById('api_key_env').value = model.api_key_env || '';
                    document.getElementById('max_tokens').value = model.max_tokens;
                    document.getElementById('max_output_tokens').value = model.max_output_tokens || '';
                    document.getElementById('input_cost_per_token').value = model.input_cost_per_token;
                    document.getElementById('output_cost_per_token').value = model.output_cost_per_token;
                    document.getElementById('supports_function_calling').checked = model.supports_function_calling;
                    document.getElementById('supports_vision').checked = model.supports_vision;
                    document.getElementById('supports_streaming').checked = model.supports_streaming;
                    document.getElementById('api_key_required').checked = model.api_key_required;
                    document.getElementById('is_active').checked = model.is_active;
                    document.getElementById('description').value = model.description || '';

                    document.getElementById('modelModal').style.display = 'block';
                } catch (error) {
                    alert('Error loading model: ' + error.message);
                }
            }

            async function saveModel() {
                const modelId = document.getElementById('model_id').value;
                const isEdit = !!modelId;

                const data = {
                    model_name: document.getElementById('model_name').value,
                    provider: document.getElementById('provider').value,
                    litellm_model: document.getElementById('litellm_model').value,
                    api_base: document.getElementById('api_base').value || null,
                    api_key_env: document.getElementById('api_key_env').value || null,
                    max_tokens: parseInt(document.getElementById('max_tokens').value),
                    max_output_tokens: document.getElementById('max_output_tokens').value
                        ? parseInt(document.getElementById('max_output_tokens').value)
                        : null,
                    input_cost_per_token: parseFloat(document.getElementById('input_cost_per_token').value),
                    output_cost_per_token: parseFloat(document.getElementById('output_cost_per_token').value),
                    supports_function_calling: document.getElementById('supports_function_calling').checked,
                    supports_vision: document.getElementById('supports_vision').checked,
                    supports_streaming: document.getElementById('supports_streaming').checked,
                    api_key_required: document.getElementById('api_key_required').checked,
                    is_active: document.getElementById('is_active').checked,
                    description: document.getElementById('description').value || null
                };

                try {
                    const url = isEdit ? `/api/v1/admin/models/${modelId}` : '/api/v1/admin/models';
                    const method = isEdit ? 'PUT' : 'POST';

                    const response = await fetch(url, {
                        method: method,
                        headers: {
                            'Content-Type': 'application/json'
                        },
                        body: JSON.stringify(data)
                    });

                    if (!response.ok) {
                        const error = await response.json();
                        throw new Error(error.detail || 'Failed to save model');
                    }

                    const result = await response.json();
                    alert(result.message || 'Model saved successfully!');
                    closeModal();
                    table.ajax.reload();
                } catch (error) {
                    alert('Error saving model: ' + error.message);
                }
            }

            async function toggleModel(modelId) {
                if (!confirm('Toggle model status?')) return;

                try {
                    const response = await fetch(`/api/v1/admin/models/${modelId}/toggle`, {
                        method: 'POST'
                    });

                    if (!response.ok) throw new Error('Failed to toggle model');

                    const result = await response.json();
                    alert(result.message);
                    table.ajax.reload();
                } catch (error) {
                    alert('Error toggling model: ' + error.message);
                }
            }

            async function deleteModel(modelId) {
                if (!confirm('Are you sure you want to delete this model? (Soft delete - sets is_active=FALSE)')) return;

                try {
                    const response = await fetch(`/api/v1/admin/models/${modelId}`, {
                        method: 'DELETE'
                    });

                    if (!response.ok) throw new Error('Failed to delete model');

                    const result = await response.json();
                    alert(result.message);
                    table.ajax.reload();
                } catch (error) {
                    alert('Error deleting model: ' + error.message);
                }
            }

            // Close modal when clicking outside
            window.onclick = function(event) {
                const modal = document.getElementById('modelModal');
                if (event.target == modal) {
                    closeModal();
                }
            }
        </script>
    </body>
    </html>
    """)


# ============================================================================
# Policies Management Page (DataTables)
# ============================================================================

@router.get("/policies", response_class=HTMLResponse)
async def admin_policies_page(
    request: Request,
    user: UserSession = Depends(require_admin)
):
    """Admin policies management page with DataTables grid"""

    return HTMLResponse("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Policy Management - LLM Gateway</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">

        <!-- jQuery 3.7.0 -->
        <script src="https://code.jquery.com/jquery-3.7.0.min.js"></script>

        <!-- DataTables 1.13.7 CSS -->
        <link rel="stylesheet" href="https://cdn.datatables.net/1.13.7/css/jquery.dataTables.min.css">

        <!-- DataTables 1.13.7 JS -->
        <script src="https://cdn.datatables.net/1.13.7/js/jquery.dataTables.min.js"></script>

        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body {
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
                background: #f5f5f5;
                padding: 20px;
            }
            .container {
                max-width: 1600px;
                margin: 0 auto;
                background: white;
                padding: 30px;
                border-radius: 8px;
                box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
            }
            .header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 30px;
                padding-bottom: 20px;
                border-bottom: 2px solid #f0f0f0;
            }
            h1 {
                color: #333;
                font-size: 28px;
            }
            .btn {
                padding: 10px 20px;
                background: #1976d2;
                color: white;
                border: none;
                border-radius: 5px;
                cursor: pointer;
                font-size: 14px;
                text-decoration: none;
                display: inline-block;
                transition: background 0.2s;
            }
            .btn:hover {
                background: #1565c0;
            }
            .btn-small {
                padding: 5px 10px;
                font-size: 12px;
                margin: 2px;
            }
            .badge {
                display: inline-block;
                padding: 4px 8px;
                border-radius: 12px;
                font-size: 11px;
                font-weight: 600;
            }
            .badge-block {
                background: #ffebee;
                color: #c62828;
            }
            .badge-fallback {
                background: #fff3e0;
                color: #f57c00;
            }
            .badge-throttle {
                background: #e3f2fd;
                color: #1976d2;
            }
            .info-box {
                background: #e3f2fd;
                border-left: 4px solid #1976d2;
                padding: 15px;
                margin-bottom: 20px;
                border-radius: 4px;
            }
            table.dataTable {
                font-size: 14px;
            }
            table.dataTable thead th {
                background: #f8f9fa;
                font-weight: 600;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>📋 Usage Policy Management</h1>
                <div>
                    <a href="/admin/policies-ui" class="btn">➕ Create New Policy</a>
                    <a href="/admin/dashboard" class="btn">← Back</a>
                </div>
            </div>

            <div class="info-box">
                <strong>ℹ️ Policy Management:</strong>
                This page shows all usage policies. Click "Edit" to modify policy details,
                or "Create New Policy" to add a new policy with advanced features
                (model transformation, PEAK detection, budget controls).
            </div>

            <table id="policiesTable" class="display" style="width:100%">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>Policy Name</th>
                        <th>Daily Limit</th>
                        <th>Monthly Limit</th>
                        <th>Over Limit Action</th>
                        <th>Daily Cost Limit</th>
                        <th>Monthly Cost Limit</th>
                        <th>PEAK Detection</th>
                        <th>Actions</th>
                    </tr>
                </thead>
            </table>
        </div>

        <script>
            $(document).ready(function() {
                $('#policiesTable').DataTable({
                    ajax: {
                        url: '/admin/policies',
                        dataSrc: ''
                    },
                    columns: [
                        { data: 'id' },
                        { data: 'policy_name' },
                        {
                            data: null,
                            render: function(row) {
                                if (!row.use_daily_limit) return 'Unlimited';
                                return row.daily_token_limit.toLocaleString() + ' tokens';
                            }
                        },
                        {
                            data: null,
                            render: function(row) {
                                if (!row.use_monthly_limit) return 'Unlimited';
                                return row.monthly_token_limit.toLocaleString() + ' tokens';
                            }
                        },
                        {
                            data: 'over_limit_action',
                            render: function(data) {
                                if (data === 'BLOCK') return '<span class="badge badge-block">BLOCK</span>';
                                if (data === 'FALLBACK') return '<span class="badge badge-fallback">FALLBACK</span>';
                                if (data === 'RPM_THROTTLE') return '<span class="badge badge-throttle">THROTTLE</span>';
                                return data;
                            }
                        },
                        {
                            data: null,
                            render: function(row) {
                                if (!row.use_daily_cost_limit) return 'No limit';
                                return '$' + row.daily_cost_limit;
                            }
                        },
                        {
                            data: null,
                            render: function(row) {
                                if (!row.use_monthly_cost_limit) return 'No limit';
                                return '$' + row.monthly_cost_limit;
                            }
                        },
                        {
                            data: 'enable_peak_detection',
                            render: function(data) {
                                return data ? '✅ Enabled' : '❌ Disabled';
                            }
                        },
                        {
                            data: null,
                            orderable: false,
                            render: function(row) {
                                return `<a href="/admin/policies-ui?policy_id=${row.id}" class="btn btn-small">Edit</a>`;
                            }
                        }
                    ],
                    pageLength: 25,
                    order: [[1, 'asc']], // Sort by policy name
                    language: {
                        search: "Search policies:",
                        lengthMenu: "Show _MENU_ policies per page"
                    }
                });
            });
        </script>
    </body>
    </html>
    """)
