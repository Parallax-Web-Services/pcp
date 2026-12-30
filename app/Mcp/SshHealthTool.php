<?php

namespace App\Mcp;

use App\Services\SshFailure;
use App\Services\SshWorker;
use Illuminate\Contracts\JsonSchema\JsonSchema;
use Laravel\Mcp\Request;
use Laravel\Mcp\Response;
use Laravel\Mcp\ResponseFactory;
use Laravel\Mcp\Server\Tool;
use Laravel\Mcp\Server\Tools\Annotations\IsReadOnly;

#[IsReadOnly]
final class SshHealthTool extends Tool
{
    public function __construct(
        private readonly SshWorker $worker,
        string $name,
        private readonly array $choices,
    ) {
        $this->name = $name;
        [$this->title, $this->description] = match ($name) {
            'pcp_ssh_health' => ['Check host health', 'Read Linux uptime, CPU count, load averages, memory and root filesystem usage.'],
            'pcp_ssh_service' => ['Check service', 'Read systemd load and active state for an approved service.'],
            'pcp_ssh_application' => ['Check application', 'Read HTTP status and latency for an approved local health endpoint. Redirects are not followed.'],
        };
    }

    public function schema(JsonSchema $schema): array
    {
        return $this->choices ? ['name' => $schema->string()->enum($this->choices)->required()] : [];
    }

    public function handle(Request $request): Response|ResponseFactory
    {
        try {
            return Response::structured($this->worker->call($this->name, $request->all()));
        } catch (SshFailure $failure) {
            return Response::error($failure->getMessage());
        }
    }
}
