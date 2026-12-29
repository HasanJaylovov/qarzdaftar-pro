package uz.qarzdaftar.pro

import android.content.Context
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
import java.util.UUID
import java.util.concurrent.TimeUnit

class V25SyncWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        try {
            val session = V25AuthRepository(applicationContext).currentSession()
                ?: return@withContext Result.success()
            val preferences = applicationContext.getSharedPreferences("qarzfy_v25_sync_device", Context.MODE_PRIVATE)
            val deviceKey = "device_id_${session.storeId}_${session.userId}"
            val deviceId = preferences.getString(deviceKey, null) ?: UUID.randomUUID().toString().also {
                preferences.edit().putString(deviceKey, it).apply()
            }
            val deviceName = (android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL).take(120)
            val client = V25SyncClient()
            client.registerDevice(session.accessToken, deviceId, deviceName)

            val database = QarzFyDatabase(applicationContext)

            suspend fun pullAll(): Boolean {
                repeat(20) {
                    val page = client.pull(session.accessToken, deviceId, database.getSyncCursor(session.storeId), 100)
                    database.applyPulledChanges(page.changes, page.nextCursor, session.storeId)
                    if (!page.hasMore) return true
                }
                return false
            }

            // Pull first so a second phone can map records already present in the cloud
            // before it queues its own local V11/V25 data for migration.
            if (!pullAll()) return@withContext Result.retry()
            database.seedExistingRecordsForSync()

            val pending = database.getPendingSyncOperations(50)
            if (pending.isNotEmpty()) {
                val results = client.push(session.accessToken, deviceId, pending)
                val handled = HashSet<String>()
                for (index in 0 until results.length()) {
                    val result = results.optJSONObject(index) ?: continue
                    val operationId = result.optString("operation_id")
                    if (operationId.isBlank()) continue
                    val operation = pending.firstOrNull { it.operationId == operationId } ?: continue
                    when (result.optString("status")) {
                        "accepted", "already_applied" -> {
                            database.acknowledgeSyncOperation(
                                operationId,
                                operation.entityType,
                                operation.localId,
                                result.optInt("version", operation.expectedVersion + 1)
                            )
                            handled.add(operationId)
                        }
                        "conflict", "rejected" -> {
                            database.markSyncOperationConflict(
                                operationId,
                                result.optString("error").ifBlank { "Server rejected this sync operation" }
                            )
                            handled.add(operationId)
                        }
                    }
                }
                if (handled.size < pending.size || pending.size >= 50) return@withContext Result.retry()
            }

            if (!pullAll()) return@withContext Result.retry()
            if (!SmsGatewayTokenStore(applicationContext).loadToken().isNullOrBlank()) {
                OwnerPhoneSmsScheduler.start(applicationContext)
            }
            if (database.getPendingSyncCount() > 0) Result.retry() else Result.success()
        } catch (error: V25AuthClient.V25ApiException) {
            if (error.statusCode == 401 || error.statusCode == 403) {
                V25SessionStore(applicationContext).clear()
                Result.success()
            } else if (error.statusCode >= 500 || error.statusCode == 429) {
                Result.retry()
            } else {
                Result.failure()
            }
        } catch (_: Exception) {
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
            .enqueueUniqueWork(IMMEDIATE_NAME, ExistingWorkPolicy.KEEP, request)
    }

    fun stop(context: Context) {
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(PERIODIC_NAME)
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(IMMEDIATE_NAME)
    }
}
