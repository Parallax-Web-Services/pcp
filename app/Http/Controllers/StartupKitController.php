<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class StartupKitController
{
    private const KITS = [
        'host' => [
            'title' => 'Web hosting company',
            'goal' => 'Bring the first customer online and prove you can recover their site.',
            'steps' => [
                'identity' => ['Brand the customer portal', 'Add your business name, logo, sign-in message and support address. Check the sign-in page in a private window.', 'branding.edit', 'Branding'],
                'nodes' => ['Register public servers', 'Record each node’s public web addresses. Identify any shared IPs before promising a customer a DNS target.', 'nodes.index', 'Cloud nodes'],
                'migrate' => ['Rehearse a customer migration', 'Import a test account. Review domain aliases, PHP compatibility and databases. Keep the source online while checking the copy.', 'imports.index', 'Migrations'],
                'recover' => ['Test recovery', 'Choose a backup and restore it to a separate test domain. Verify a page, an upload and a scheduled task before accepting live data.', 'sites.index', 'Site backups'],
                'account' => ['Separate customer accounts', 'Create a client and grant access only to their sites. Sign in as that client and confirm that other customers and server controls are hidden.', 'clients.create', 'Add client'],
                'launch' => ['Verify the first cutover', 'Set the expected node under site Settings. Confirm the public route and certificate, then check DNS, HTTPS and support contact details with the customer.', 'sites.index', 'Check destinations'],
            ],
        ],
        'agency' => [
            'title' => 'Software agency with hosting',
            'goal' => 'Deliver a client project and keep responsibility for hosting clear after launch.',
            'steps' => [
                'identity' => ['Introduce your agency', 'Set the portal name, welcome message and support inbox. Tell clients how to request a change or report an incident.', 'branding.edit', 'Branding'],
                'project' => ['Set up a client project', 'Add the primary domain and aliases. Agree on a preview address and keep production DNS unchanged while the client reviews the work.', 'sites.create', 'Add site'],
                'preview' => ['Prepare a review build', 'Deploy a known release to staging or prepare a builder draft. Review it with the client on desktop and mobile. Record the approved version.', 'sites.index', 'Open projects'],
                'rollback' => ['Prepare the launch plan', 'Record the current release and DNS values. Verify the backup, rollback steps and who can approve the cutover.', 'sites.index', 'Review releases'],
                'launch' => ['Check the live project', 'Choose the expected node and any redirect under Settings. Verify the public page, primary calls to action and certificate after cutover.', 'sites.index', 'Check destinations'],
                'handoff' => ['Hand over client access', 'Give the client only the project access agreed in the contract. Confirm the support window, maintenance owner and next review date.', 'clients.create', 'Add client'],
            ],
        ],
    ];

    public function index(Request $request)
    {
        $kit = $request->query('kit', 'host');
        abort_unless(is_string($kit) && isset(self::KITS[$kit]), 404);
        $done = DB::table('startup_kit_steps')->where('operator_id', $request->user()->id)
            ->where('kit', $kit)->pluck('step')->all();

        return view('startup-kits', [
            'kit' => $kit, 'kits' => self::KITS, 'steps' => self::KITS[$kit]['steps'], 'done' => $done,
        ]);
    }

    public function update(Request $request, string $kit, string $step)
    {
        abort_unless(isset(self::KITS[$kit]['steps'][$step]), 404);
        $request->validate(['complete' => 'required|boolean']);
        $entry = ['operator_id' => $request->user()->id, 'kit' => $kit, 'step' => $step];
        if ($request->boolean('complete')) {
            DB::table('startup_kit_steps')->insertOrIgnore($entry);
        } else {
            DB::table('startup_kit_steps')->where($entry)->delete();
        }

        return to_route('kits.index', ['kit' => $kit])->withFragment($step);
    }
}
