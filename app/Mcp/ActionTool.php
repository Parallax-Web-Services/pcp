<?php

namespace App\Mcp;

use App\Services\McpActions;
use DomainException;
use Illuminate\Contracts\JsonSchema\JsonSchema;
use Laravel\Mcp\Request;
use Laravel\Mcp\Response;
use Laravel\Mcp\ResponseFactory;
use Laravel\Mcp\Server\Tool;

final class ActionTool extends Tool
{
    public function __construct(string $name, string $title)
    {
        $this->name = $name;
        $this->title = 'Request approval · '.$title;
        $this->description = $title.'. Creates a pending request for operator review. This tool cannot approve or execute it.';
    }

    public function schema(JsonSchema $schema): array
    {
        return ['domain' => $schema->string()->max(253)->required()] + match ($this->name) {
            'pcp_request_deploy' => [
                'release' => $schema->string()->description('Full hash of a Git bundle staged by the host operator.')->required(),
            ],
            'pcp_request_release' => [
                'release' => $schema->string()->description('Full installed release hash to activate, including for rollback.')->required(),
            ],
            'pcp_request_disable_job' => ['job' => $schema->string()->max(32)->required()],
            'pcp_request_dns' => ['address' => $schema->string()->description('Public IPv4 or IPv6 address for this exact name.')->required()],
            default => [],
        };
    }

    public function handle(Request $request, McpActions $actions): Response|ResponseFactory
    {
        try {
            return Response::structured($actions->submit(request()->attributes->get('mcpToken'), $this->name, $request->all()));
        } catch (DomainException $error) {
            return Response::error($error->getMessage());
        }
    }
}
