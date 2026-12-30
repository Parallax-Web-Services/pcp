<?php

namespace App\Mcp;

use App\Services\SshHealth;
use DomainException;
use Laravel\Mcp\Request;
use Laravel\Mcp\Response;
use Laravel\Mcp\ResponseFactory;
use Laravel\Mcp\Server\Tool;
use Laravel\Mcp\Server\Tools\Annotations\IsReadOnly;

#[IsReadOnly]
final class SshHealthTool extends Tool
{
    protected string $name = 'pcp_ssh_health';
    protected string $title = 'Check host health';
    protected string $description = 'Read Linux uptime, load averages, available memory and root filesystem usage from the configured SSH host.';

    public function __construct(private readonly string $alias) {}

    public function handle(Request $request, SshHealth $health): Response|ResponseFactory
    {
        if ($request->all() !== []) {
            return Response::error('This check accepts no arguments.');
        }

        try {
            return Response::structured($health->inspect($this->alias));
        } catch (DomainException $error) {
            return Response::error($error->getMessage());
        }
    }
}
