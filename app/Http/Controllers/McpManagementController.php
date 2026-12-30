<?php

namespace App\Http\Controllers;

use App\Models\McpToken;
use App\Models\Operator;
use App\Services\McpActions;
use App\Services\McpAudit;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class McpManagementController
{
    public function activity(Request $request)
    {
        $user = $request->user();
        $events = DB::table('pcp_mcp_events as e')->leftJoin('pcp_operators as u', 'u.id', '=', 'e.user_id')
            ->select('e.*', 'u.username')->when(! $user->is_staff, fn ($q) => $q->where('user_id', $user->id))
            ->when($request->integer('token') > 0, fn ($q) => $q->where('e.token_id', $request->integer('token')))
            ->latest('e.id')->simplePaginate(40)->withQueryString();

        return view('mcp.activity', compact('events'));
    }

    public function approvals()
    {
        $requests = DB::table('pcp_mcp_requests as r')->leftJoin('pcp_operators as u', 'u.id', '=', 'r.user_id')
            ->select('r.*', 'u.username')
            ->orderByRaw("CASE WHEN r.state='pending' AND r.expires_at > ? THEN 0 ELSE 1 END", [now()])
            ->latest('r.created_at')->orderBy('r.id')->simplePaginate(20);

        return view('mcp.approvals', compact('requests'));
    }

    public function review(Request $request, string $id, McpActions $actions)
    {
        $fields = $request->validate(['decision' => 'required|in:approve,reject', 'confirmation' => 'nullable|string|max:253']);
        try {
            $status = $actions->review($request->user(), $id, $fields['decision'] === 'approve', $fields['confirmation'] ?? '');
        } catch (DomainException $error) {
            return back()->withErrors(['approval' => $error->getMessage()]);
        }
        if ($status === 'unconfirmed') {
            return back()->withErrors(['approval' => 'No host confirmation. Check host state before requesting another change.']);
        }

        return to_route('mcp.approvals')->with('status', 'Request '.$status.'.');
    }

    public function plans()
    {
        $accounts = Operator::select('id', 'username')->orderBy('username')->simplePaginate(30);
        $ids = $accounts->pluck('id');
        $plans = DB::table('pcp_mcp_plans')->whereIn('user_id', $ids)->get()->keyBy('user_id');
        $usage = DB::table('pcp_mcp_events')->whereIn('user_id', $ids)->where('created_at', '>=', now('UTC')->startOfMonth())
            ->whereIn('event', array_keys(McpToken::READ + McpToken::GLOBAL + McpToken::ACTIONS))
            ->whereNotIn('result', ['denied', 'quota'])->groupBy('user_id')->selectRaw('user_id, count(*) as calls')->pluck('calls', 'user_id');
        $counts = McpToken::whereIn('user_id', $ids)->where('expires_at', '>', now())
            ->groupBy('user_id')->selectRaw('user_id, count(*) as tokens')->pluck('tokens', 'user_id');

        return view('mcp.plans', compact('accounts', 'usage', 'counts', 'plans'));
    }

    public function savePlan(Request $request, Operator $account)
    {
        $fields = $request->validate([
            'name' => 'required|string|max:80', 'monthly_calls' => 'nullable|integer|min:0|max:100000000',
            'max_tokens' => 'nullable|integer|min:0|max:10000', 'expires_at' => 'nullable|date_format:Y-m-d',
        ]);
        DB::transaction(function () use ($account, $fields, $request) {
            DB::table('pcp_mcp_plans')->upsert([[
                'user_id' => $account->id, 'name' => $fields['name'], 'monthly_calls' => $fields['monthly_calls'] ?? null,
                'max_tokens' => $fields['max_tokens'] ?? null, 'created_at' => now(), 'updated_at' => now(),
                'expires_at' => isset($fields['expires_at']) ? $fields['expires_at'].' 23:59:59' : null,
            ]], ['user_id'], ['name', 'monthly_calls', 'max_tokens', 'expires_at', 'updated_at']);
            McpAudit::record($request->user()->id, null, 'plan.updated', 'saved', $account->username);
        });

        return back()->with('status', 'Updated MCP access for '.$account->username.'.');
    }
}
