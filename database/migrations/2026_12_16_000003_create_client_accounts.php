<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        // A non-staff record from the pilot is not a client unless explicitly enrolled.
        Schema::create('pcp_clients', function (Blueprint $table) {
            $table->foreignId('user_id')->primary()->constrained('pcp_operators')->cascadeOnDelete();
            $table->string('name', 120);
            $table->json('hosting');
            $table->json('builders');
            $table->dateTime('temporary_until')->nullable();
            $table->unsignedBigInteger('session_version')->default(1);
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('pcp_clients');
    }
};
