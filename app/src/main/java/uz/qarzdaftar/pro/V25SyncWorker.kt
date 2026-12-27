package uz.qarzdaftar.pro

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.util.UUID
import java.util.concurrent.TimeUnit

class V25SyncWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        var activeSession: V25AuthClient.Session? = null
        var activeDeviceKey: String? = null
        val preferences = applicationContext.getSharedPreferences("qarzfy_v25_sync_device", Context.MODE_PRIVATE)
        try {
            val session = V25AuthRepository(applicationContext).currentSession()
            if (session == null) {
                Log.w("QarzFySync", "No valid API session; local workspace remains available, sync paused")
                return@withContext Result.success()
            }
            activeSession = session
            Log.i("QarzFySync", "Worker started for role=${session.role}, store=${session.storeId}")
            val deviceKey = "device_id_${session.storeId}_${session.userId}"
            activeDeviceKey = deviceKey
            val deviceId = V25SyncClient.getOrCreateDeviceId(applicationContext, session)
            val deviceName = (android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL).take(120)
            val client = V25SyncClient()
            if (session.role.equals("owner", ignoreCase = true)) {
                client.registerDevice(session.accessToken, deviceId, deviceName)
                // SMS gateway ownership is explicit: only the phone the owner
                // linked in Profile may claim and send the store's SMS queue.
                // Never auto-register another owner's phone and rotate its token.
                if (!SmsGatewayTokenStore(applicationContext).loadToken().isNullOrBlank()) {
                    OwnerPhoneSmsScheduler.start(applicationContext)
                }
            } else if (!preferences.getBoolean("paired_$deviceKey", false)) {
                // Staff devices must be explicitly paired by the owner before any sync call.
                return@withContext Result.success()
            }

            val database = QarzFyDatabase(applicationContext)

            // Pull and commit incoming changes immediately after device registration.
            // Local balance repair or legacy import must never prevent an owner phone
            // from receiving cashier debts. The cursor advances only after local apply.
            val cursorScope = session.storeId + "_" + session.userId
            val currentCursor = database.getSyncCursor(cursorScope)
            val pull = client.pull(session.accessToken, deviceId, currentCursor)
            val changes = pull.optJSONArray("changes") ?: JSONArray()
            Log.i("QarzFySync", "Pull succeeded: changes=${changes.length()}, cursor=${currentCursor}")
            database.applyRemoteSyncChanges(changes, deviceId)
            database.saveSyncCursor(cursorScope, pull.optString("next_cursor", currentCursor))
            if (changes.length() > 0) {
                // Persist a cross-instance signal; MainActivity observes it and redraws
                // the visible ledger/balance after this worker commits the incoming feed.
                preferences.edit()
                    .putLong("last_pull_applied_$cursorScope", System.currentTimeMillis())
                    .apply()
            }

            // Non-critical local maintenance runs only after incoming changes are safely applied.
            try {
                database.reconcileSyncedClientBalances()
            } catch (maintenanceError: Exception) {
                Log.e("QarzFySync", "Balance reconciliation failed after pull; incoming changes were already applied", maintenanceError)
            }

            // Only the owner phone performs the one-time, idempotent import of legacy local debts.
            val legacyQueued = if (session.role.equals("owner", ignoreCase = true)) database.enqueueLegacyDebtSyncBatch(50) else 0
            val pending = database.getPendingSyncOperations(50)
            Log.i("QarzFySync", "Outbox pending operations=${pending.size}")
            if (pending.isNotEmpty()) {
                val results = client.push(session.accessToken, deviceId, pending)
                Log.i("QarzFySync", "Push returned ${results.length()} operation results")
                val handled = HashSet<String>()
                for (index in 0 until results.length()) {
                    val result = results.optJSONObject(index) ?: continue
                    val operationId = result.optString("operation_id")
                    if (operationId.isBlank()) continue
                    val operation = pending.firstOrNull { it.operationId == operationId } ?: continue
                    when (result.optString("status")) {
                        "accepted", "already_applied" -> {
                            database.acknowledgeSyncOperation(
                                operationId, operation.entityType, operation.localId,
                                result.optInt("version", operation.expectedVersion + 1),
                                operation.payloadJson
                            )
                            handled.add(operationId)
                        }
                        "conflict" -> {
                            val serverError = result.optString("error").ifBlank { "Server reported a sync conflict" }
                            val serverVersion = result.optInt("version", -1)
                            if (operation.entityType in setOf("client", "product", "employee", "transaction") &&
                                serverError.contains("Version mismatch", ignoreCase = true) &&
                                serverVersion >= 0
                            ) {
                                database.rebaseSyncOperation(operationId, serverVersion, serverError)
                                Log.w("QarzFySync", "Rebased transaction status update ${operation.localId} to server version $serverVersion")
                            } else {
                                database.markSyncOperationConflict(operationId, serverError)
                                Log.e("QarzFySync", "Sync conflict ${operation.entityType}/${operation.localId}: $serverError")
                            }
                            handled.add(operationId)
                        }
                        "rejected" -> {
                            val serverError = result.optString("error").ifBlank { "Server rejected this sync operation" }
                            database.markSyncOperationConflict(operationId, serverError)
                            Log.e("QarzFySync", "Rejected ${operation.entityType}/${operation.localId}: $serverError")
                            handled.add(operationId)
                        }
                    }
                }
                if (handled.size < pending.size) {
                    Log.e("QarzFySync", "Server response omitted ${pending.size - handled.size} sync operation result(s)")
                    return@withContext Result.retry()
                }
            }
            val hasMorePending = pending.size >= 50 || database.getPendingSyncCount() > 0

            // Pull first, then immediately wake the owner SIM gateway. This ensures
            // newly synchronized cashier debts are followed by an SMS queue poll.
            if (session.role.equals("owner", ignoreCase = true) && !SmsGatewayTokenStore(applicationContext).loadToken().isNullOrBlank()) {
                OwnerPhoneSmsScheduler.start(applicationContext)
            }
            when {
                pull.optBoolean("has_more", false) -> Result.retry()
                hasMorePending || legacyQueued > 0 -> {
                    V25SyncScheduler.continueAfterCurrent(applicationContext)
                    Result.success()
                }
                else -> Result.success()
            }
        } catch (error: V25AuthClient.V25ApiException) {
            Log.e("QarzFySync", "API error HTTP ${error.statusCode}: ${error.message}", error)
            if (error.statusCode == 401 || error.statusCode == 403) {
                // Authentication failure must never erase the locally encrypted session
                // or cashier pairing. Keep offline access and require an explicit fresh
                // login before the next sync attempt.
                Log.e("QarzFySync", "Authentication rejected (HTTP ${error.statusCode}); local session and pairing preserved")
                Result.success()
            } else if (error.statusCode >= 500 || error.statusCode == 429) {
                Result.retry()
            } else {
                Result.failure()
            }
        } catch (error: Exception) {
            Log.e("QarzFySync", "Sync worker failed before completing push/pull", error)
            Result.retry()
        }
    }
}

object V25SyncScheduler {
    private const val PERIODIC_NAME = "qarzfy-v25-sync-periodic"
    private const val IMMEDIATE_NAME = "qarzfy-v25-sync-immediate"

    fun start(context: Context) {
        val manager = WorkManager.getInstance(context.applicationContext)
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val periodic = PeriodicWorkRequestBuilder<V25SyncWorker>(15, TimeUnit.MINUTES)
            .setConstraints(constraints)
            .build()
        manager.enqueueUniquePeriodicWork(PERIODIC_NAME, ExistingPeriodicWorkPolicy.UPDATE, periodic)
        kick(context)
    }

    fun kick(context: Context) {
        val request = OneTimeWorkRequestBuilder<V25SyncWorker>()
            .setInitialDelay(5, TimeUnit.SECONDS)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context.applicationContext)
            // Do not drop a sync trigger when an earlier worker is still running.
            // Queue the new pass behind it so records added during a pull are not stranded.
            .enqueueUniqueWork(IMMEDIATE_NAME, ExistingWorkPolicy.APPEND_OR_REPLACE, request)
    }

    fun continueAfterCurrent(context: Context) {
        val request = OneTimeWorkRequestBuilder<V25SyncWorker>()
            .setInitialDelay(20, TimeUnit.SECONDS)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context.applicationContext).enqueue(request)
    }

    fun stop(context: Context) {
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(PERIODIC_NAME)
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(IMMEDIATE_NAME)
    }
}
