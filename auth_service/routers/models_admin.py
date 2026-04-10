"""Model Management Admin Routes"""

import logging
from fastapi import APIRouter, Request, HTTPException, Depends, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

from auth_service.models import UserSession
from auth_service.dependencies import require_admin
from database import db_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/models", tags=["model-management"])


@router.get("", response_class=HTMLResponse)
async def models_management_page(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: Model management page"""

    # Fetch models from PostgreSQL
    if not db_manager.pool:
        await db_manager.initialize()

    async with db_manager.pool.acquire() as conn:
        models = await conn.fetch("""
            SELECT
                id, model_name, provider, litellm_model,
                api_base, api_key_env, api_key_required,
                max_tokens, input_cost_per_token, output_cost_per_token,
                supports_function_calling, supports_vision,
                is_active, created_at
            FROM llm_models
            ORDER BY provider, model_name
        """)

    # Build table rows
    models_rows = ""
    for model in models:
        status_badge = "🟢 Active" if model['is_active'] else "🔴 Inactive"
        provider_badge = {
            'anthropic': '🔮 Anthropic',
            'openai': '🤖 OpenAI',
            'ollama': '🦙 Ollama',
            'google': '🔍 Google',
        }.get(model['provider'], model['provider'])

        api_info = "No API key" if not model['api_key_required'] else model['api_key_env']
        cost = f"${model['input_cost_per_token']:.6f} / ${model['output_cost_per_token']:.6f}"

        models_rows += f"""
        <tr>
            <td><strong>{model['model_name']}</strong></td>
            <td>{provider_badge}</td>
            <td><small>{model['litellm_model']}</small></td>
            <td><small>{api_info}</small></td>
            <td>{model['max_tokens']:,}</td>
            <td><small>{cost}</small></td>
            <td>{'✅' if model['supports_function_calling'] else '❌'}</td>
            <td>{'✅' if model['supports_vision'] else '❌'}</td>
            <td>{status_badge}</td>
            <td>
                <form action="/admin/models/{model['id']}/toggle" method="POST" style="display:inline">
                    <button type="submit" class="btn-small">
                        {'Disable' if model['is_active'] else 'Enable'}
                    </button>
                </form>
            </td>
        </tr>
        """

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Model Management - LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
            .container {{ max-width: 1400px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; }}
            h1 {{ color: #333; }}
            table {{ width: 100%; border-collapse: collapse; margin: 20px 0; font-size: 14px; }}
            th, td {{ padding: 10px; text-align: left; border-bottom: 1px solid #ddd; }}
            th {{ background: #f8f9fa; font-weight: bold; }}
            tr:hover {{ background: #f5f5f5; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; margin: 5px; text-decoration: none; display: inline-block; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-small {{ padding: 5px 10px; font-size: 12px; background: #28a745; color: white; border: none; border-radius: 3px; cursor: pointer; }}
            .btn-danger {{ background: #dc3545; }}
            .card {{ background: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0; }}
            input, select {{ padding: 8px; margin: 5px; width: 250px; border: 1px solid #ddd; border-radius: 4px; }}
            .form-group {{ margin: 15px 0; }}
            label {{ display: inline-block; width: 200px; font-weight: bold; }}
            .info {{ background: #d1ecf1; border-left: 4px solid #0c5460; padding: 15px; margin: 15px 0; border-radius: 4px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>🤖 LLM Model Management</h1>

            <div class="info">
                <strong>💡 Model Management:</strong><br>
                • Add/Remove models without restarting LiteLLM<br>
                • After changes, run: <code>python config/build_config_from_db.py && docker restart llm-gateway-litellm</code><br>
                • Models stored in PostgreSQL <code>llm_models</code> table
            </div>

            <div class="card">
                <h2>➕ Add New Model</h2>
                <form action="/admin/models" method="POST">
                    <div class="form-group">
                        <label>Model Name:</label>
                        <input type="text" name="model_name" placeholder="e.g., gpt-4o" required>
                    </div>

                    <div class="form-group">
                        <label>Provider:</label>
                        <select name="provider" required>
                            <option value="anthropic">🔮 Anthropic</option>
                            <option value="openai">🤖 OpenAI</option>
                            <option value="google">🔍 Google</option>
                            <option value="ollama">🦙 Ollama (Local)</option>
                        </select>
                    </div>

                    <div class="form-group">
                        <label>LiteLLM Model ID:</label>
                        <input type="text" name="litellm_model" placeholder="e.g., openai/gpt-4o" required>
                    </div>

                    <div class="form-group">
                        <label>API Base (Optional):</label>
                        <input type="text" name="api_base" placeholder="e.g., http://localhost:11434/v1">
                    </div>

                    <div class="form-group">
                        <label>API Key Env Var:</label>
                        <input type="text" name="api_key_env" placeholder="e.g., OPENAI_API_KEY">
                    </div>

                    <div class="form-group">
                        <label>Max Tokens:</label>
                        <input type="number" name="max_tokens" value="128000" required>
                    </div>

                    <div class="form-group">
                        <label>Input Cost (per token):</label>
                        <input type="number" name="input_cost" step="0.0000001" value="0.000003">
                    </div>

                    <div class="form-group">
                        <label>Output Cost (per token):</label>
                        <input type="number" name="output_cost" step="0.0000001" value="0.000015">
                    </div>

                    <button type="submit" class="btn">Add Model</button>
                </form>
            </div>

            <h2>📋 All Models</h2>
            <table>
                <thead>
                    <tr>
                        <th>Model Name</th>
                        <th>Provider</th>
                        <th>LiteLLM ID</th>
                        <th>API Key</th>
                        <th>Max Tokens</th>
                        <th>Cost (in/out)</th>
                        <th>Function Call</th>
                        <th>Vision</th>
                        <th>Status</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    {models_rows}
                </tbody>
            </table>

            <a href="/dashboard" class="btn">Back to Dashboard</a>
            <a href="/admin/models/rebuild" class="btn btn-danger">🔄 Rebuild Config</a>
        </div>
    </body>
    </html>
    """)


@router.post("")
async def create_model(
    request: Request,
    model_name: str = Form(...),
    provider: str = Form(...),
    litellm_model: str = Form(...),
    api_base: str = Form(None),
    api_key_env: str = Form(None),
    max_tokens: int = Form(...),
    input_cost: float = Form(0),
    output_cost: float = Form(0),
    user: UserSession = Depends(require_admin),
):
    """Admin: Create new model"""

    if not db_manager.pool:
        await db_manager.initialize()

    try:
        async with db_manager.pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO llm_models (
                    model_name, provider, litellm_model,
                    api_base, api_key_env, api_key_required,
                    max_tokens, max_output_tokens,
                    input_cost_per_token, output_cost_per_token,
                    supports_function_calling, supports_vision,
                    is_active
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, TRUE)
            """,
                model_name, provider, litellm_model,
                api_base, api_key_env, bool(api_key_env),
                max_tokens, max_tokens // 2,
                input_cost, output_cost,
                True, False
            )

        logger.info(f"Model created by {user.user_id}: {model_name}")
        return RedirectResponse(url="/admin/models", status_code=status.HTTP_303_SEE_OTHER)

    except Exception as e:
        logger.error(f"Error creating model: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to create model: {str(e)}")


@router.post("/{model_id}/toggle")
async def toggle_model(
    model_id: int,
    user: UserSession = Depends(require_admin),
):
    """Admin: Enable/Disable model"""

    if not db_manager.pool:
        await db_manager.initialize()

    async with db_manager.pool.acquire() as conn:
        await conn.execute("""
            UPDATE llm_models
            SET is_active = NOT is_active,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = $1
        """, model_id)

    logger.info(f"Model {model_id} toggled by {user.user_id}")
    return RedirectResponse(url="/admin/models", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/rebuild")
async def rebuild_config_page(
    user: UserSession = Depends(require_admin),
):
    """Admin: Rebuild config.yaml from PostgreSQL"""

    return HTMLResponse("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Rebuild Config</title>
        <style>
            body { font-family: Arial, sans-serif; padding: 20px; text-align: center; }
            .card { max-width: 600px; margin: 50px auto; padding: 30px; border: 1px solid #ddd; border-radius: 8px; }
            .btn { padding: 10px 20px; background: #dc3545; color: white; border: none; border-radius: 5px; cursor: pointer; margin: 10px; text-decoration: none; display: inline-block; }
            code { background: #f5f5f5; padding: 15px; display: block; margin: 20px 0; border-radius: 5px; }
        </style>
    </head>
    <body>
        <div class="card">
            <h1>🔄 Rebuild LiteLLM Config</h1>
            <p>Run this command to rebuild config.yaml from PostgreSQL:</p>
            <code>
                python config/build_config_from_db.py<br>
                docker restart llm-gateway-litellm
            </code>
            <p><strong>⚠️ This will restart LiteLLM service (brief downtime)</strong></p>
            <a href="/admin/models" class="btn">Back to Models</a>
        </div>
    </body>
    </html>
    """)
