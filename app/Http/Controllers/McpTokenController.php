<?php

namespace App\Http\Controllers;

use App\Models\McpToken;
use App\Models\Operator;
use App\Services\McpActions;
use App\Services\McpAudit;
use App\Services\McpInventory;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\Rule;
use Illuminate\Validation\ValidationException;
use SensitiveParameter;

class McpTokenController
{
    public function __construct(private McpInventory $inventory) {}

    public function index(Request $request)
    {
        return $this->page($request->user());
    }

    public function store(Request $request)
    {
        $user = $request->user();
        $read = McpToken::readTools($user);
        $actions = $user->is_staff ? McpActions::available() : [];
        $data = $request->validate([
            'name' => 'required|string|max:80', 'days' => 'sometimes|integer|between:1,90',
            'tools' => 'sometimes|array|min:1', 'tools.*' => ['string', 'distinct', Rule::in([...$read, ...array_keys($actions)])],
            'scope' => 'sometimes|in:all,selected', 'sites' => 'sometimes|array|max:500', 'sites.*' => 'string|max:253|distinct',
        ]);
        $sites = $data['sites'] ?? null;
        if ($sites !== null || ($data['scope'] ?? null) === 'selected') {
            if (! $sites || array_diff($sites, array_keys($this->inventory->visibleSites($user)))) {
                throw ValidationException::withMessages(['sites' => 'Choose at least one available site.']);
            }
        }
        // Preserve v1 form submissions. An empty explicit selection must never fall back to full access.
        $tools = $data['tools'] ?? (isset($data['scope']) ? [] : array_diff($read, ['pcp_fleet_overview']));
        if ($sites !== null) {
            $tools = array_values(array_diff($tools, array_keys(McpToken::GLOBAL)));
        }
        if (! $tools) {
            throw ValidationException::withMessages(['tools' => 'Choose at least one tool valid for this selection.']);
        }
        [, $plain] = McpToken::issue($user, $data['name'], $tools, $sites, 1440 * (int) ($data['days'] ?? 30));

        // Keep the secret out of session flash data and URLs.
        return $this->page($user, $plain);
    }

    public function destroy(Request $request, string $token)
    {
        $user = $request->user();
        DB::transaction(function () use ($user, $token) {
            $deleted = McpToken::where('user_id', $user->id)->whereKey($token)->delete();
            abort_unless($deleted, 404);
            McpAudit::record($user->id, (int) $token, 'token.revoked', 'revoked');
        });

        return to_route('mcp.index')->with('status', 'MCP token revoked.');
    }

    private function page(Operator $user, #[SensitiveParameter] ?string $plain = null)
    {
        $tokens = McpToken::where('user_id', $user->id)->latest('id')->get();
        $endpoint = config('pcp.hostname') ? 'https://'.config('pcp.hostname').'/mcp' : url('/mcp');
        $actions = $user->is_staff ? McpActions::available() : [];
        try {
            $sites = $this->inventory->visibleSites($user);
        } catch (DomainException) {
            $sites = null;
        }
        $plan = DB::table('pcp_mcp_plans')->where('user_id', $user->id)->first();
        $usage = McpAudit::usage($user->id)->count();

        return response()->view('mcp', compact('user', 'tokens', 'endpoint', 'plain', 'sites', 'actions', 'plan', 'usage'))
            ->header('Cache-Control', 'private, no-store');
    }
}
