<?php

namespace App\Http\Controllers;

use App\Models\McpToken;
use App\Models\Operator;
use Illuminate\Http\Request;
use SensitiveParameter;

class McpTokenController
{
    public function index(Request $request)
    {
        return $this->page($request->user());
    }

    public function store(Request $request)
    {
        $data = $request->validate([
            'name' => 'required|string|max:80',
            'days' => 'sometimes|integer|between:1,90',
        ]);
        $user = $request->user();
        $plain = 'pcp_'.bin2hex(random_bytes(32));
        $token = new McpToken;
        $token->user()->associate($user);
        $token->is_staff = $user->is_staff;
        $token->client_version = $user->is_staff ? null : $user->client->session_version;
        $token->name = $data['name'];
        $token->token_hash = hash('sha256', $plain);
        $token->expires_at = now()->addDays((int) ($data['days'] ?? 30));
        $token->save();

        // Return the secret directly so it never enters session flash data or a URL.
        return $this->page($user, $plain);
    }

    public function destroy(Request $request, string $token)
    {
        $deleted = McpToken::where('user_id', $request->user()->id)->whereKey($token)->delete();
        abort_unless($deleted, 404);

        return to_route('mcp.index')->with('status', 'MCP token revoked.');
    }

    private function page(Operator $user, #[SensitiveParameter] ?string $plain = null)
    {
        $tokens = McpToken::where('user_id', $user->id)->latest('id')->get();
        $endpoint = config('pcp.hostname') ? 'https://'.config('pcp.hostname').'/mcp' : url('/mcp');

        return response()->view('mcp', compact('user', 'tokens', 'endpoint', 'plain'))
            ->header('Cache-Control', 'private, no-store');
    }
}
