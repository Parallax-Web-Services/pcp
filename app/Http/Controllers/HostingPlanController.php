<?php

namespace App\Http\Controllers;

use App\Services\AperturePlanner;
use Illuminate\Http\Request;
use Illuminate\Validation\ValidationException;
use InvalidArgumentException;

class HostingPlanController
{
    public function __construct(private AperturePlanner $planner) {}

    public function show()
    {
        return $this->page();
    }

    public function preview(Request $request)
    {
        $fields = $request->validate([
            'profile' => 'required|string|max:64',
            'site' => 'required|string|max:48',
            'hostname' => 'required|string|max:254',
            'origin' => 'nullable|string|max:107',
        ]);

        try {
            $plan = $this->planner->plan($fields['profile'], $fields['site'], $fields['hostname'], $fields['origin'] ?? '');
        } catch (InvalidArgumentException $error) {
            throw ValidationException::withMessages(['plan' => $error->getMessage()]);
        }

        return $this->page($fields, $plan);
    }

    private function page(array $fields = [], ?array $plan = null)
    {
        return view('hosting-plan', [
            'profiles' => $this->planner->catalog()['profiles'],
            'fields' => $fields,
            'plan' => $plan,
        ]);
    }
}
