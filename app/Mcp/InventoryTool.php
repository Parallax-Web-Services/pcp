<?php

namespace App\Mcp;

use App\Services\McpInventory;
use DomainException;
use Illuminate\Contracts\JsonSchema\JsonSchema;
use Laravel\Mcp\Request;
use Laravel\Mcp\Response;
use Laravel\Mcp\ResponseFactory;
use Laravel\Mcp\Server\Tool;
use Laravel\Mcp\Server\Tools\Annotations\IsReadOnly;

#[IsReadOnly]
final class InventoryTool extends Tool
{
    public function __construct(string $name, string $title, string $description)
    {
        $this->name = $name;
        $this->title = $title;
        $this->description = $description;
    }

    public function schema(JsonSchema $schema): array
    {
        return match ($this->name) {
            'pcp_list_sites' => [
                'query' => $schema->string()->max(253)->description('Part of a domain or alias.'),
                'limit' => $schema->integer()->min(1)->max(100)->default(50),
                'offset' => $schema->integer()->min(0)->max(100000)->default(0),
            ],
            'pcp_get_site', 'pcp_check_destination' => [
                'domain' => $schema->string()->max(254)->description('An attached hostname without a URL scheme or path.')->required(),
            ] + ($this->name === 'pcp_check_destination' ? ['refresh' => $schema->boolean()->default(false)] : []),
            'pcp_list_servers', 'pcp_fleet_overview' => [],
        };
    }

    public function handle(Request $request, McpInventory $inventory): ResponseFactory|Response
    {
        try {
            return Response::structured($inventory->call(request()->user(), $this->name, $request->all(), request()->attributes->get('mcpToken')->sites));
        } catch (DomainException $error) {
            return Response::error($error->getMessage());
        }
    }
}
