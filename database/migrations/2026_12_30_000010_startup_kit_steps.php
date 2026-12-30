<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('startup_kit_steps', function (Blueprint $table) {
            $table->foreignId('operator_id')->constrained('pcp_operators')->cascadeOnDelete();
            $table->string('kit', 32);
            $table->string('step', 32);
            $table->primary(['operator_id', 'kit', 'step']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('startup_kit_steps');
    }
};
