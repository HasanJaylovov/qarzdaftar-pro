package uz.qarzdaftar.pro

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SmsManager
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

class OwnerPhoneSmsWorker(
    appContext: android.content.Context,
    params: WorkerParameters
) : Worker(appContext, params) {
    override fun doWork(): Result {
        val tokens = SmsGatewayTokenStore(applicationContext)
        val token = tokens.loadToken() ?: return Result.success()
        val client = V25SmsGatewayClient()
        val jobs = try {
            client.fetchJobs(token)
        } catch (error: Exception) {
            if (error is SmsGatewayApiException && error.statusCode in 401..403) {
                tokens.clear()
                return Result.success()
            }
            return Result.retry()
        }

        for (job in jobs) {
            if (tokens.wasSent(job.id)) {
                try { client.report(token, job.id, sent = true) } catch (_: Exception) { return Result.retry() }
                continue
            }

            val permission = ContextCompat.checkSelfPermission(applicationContext, Manifest.permission.SEND_SMS)
            if (permission != PackageManager.PERMISSION_GRANTED) {
                try { client.report(token, job.id, sent = false, error = "Asosiy telefonda SMS yuborish ruxsati berilmagan") }
                catch (_: Exception) { return Result.retry() }
                continue
            }

            try {
                val manager = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    applicationContext.getSystemService(SmsManager::class.java) ?: SmsManager.getDefault()
                } else {
                    @Suppress("DEPRECATION")
                    SmsManager.getDefault()
                }
                val parts = manager.divideMessage(job.message)
                if (parts.size > 1) manager.sendMultipartTextMessage(job.phone, null, parts, null, null)
                else manager.sendTextMessage(job.phone, null, job.message, null, null)
                // Persist before network acknowledgement to avoid resending after an ACK timeout.
                tokens.markSent(job.id)
                client.report(token, job.id, sent = true)
            } catch (error: Exception) {
                if (error is SmsGatewayApiException && error.statusCode in 401..403) {
                    tokens.clear()
                    return Result.success()
                }
                try {
                    client.report(token, job.id, sent = false, error = error.message ?: "SMS yuborishda xatolik")
                } catch (reportError: Exception) {
                    if (reportError is SmsGatewayApiException && reportError.statusCode in 401..403) {
                        tokens.clear()
                        return Result.success()
                    }
                    return Result.retry()
                }
            }
        }
        return Result.success()
    }
}

object OwnerPhoneSmsScheduler {
    private const val PERIODIC_NAME = "qarzfy-owner-phone-sms-periodic"
    private const val IMMEDIATE_NAME = "qarzfy-owner-phone-sms-immediate"

    fun start(context: android.content.Context) {
        val manager = WorkManager.getInstance(context.applicationContext)
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val periodic = PeriodicWorkRequestBuilder<OwnerPhoneSmsWorker>(15, TimeUnit.MINUTES)
            .setConstraints(constraints)
            .build()
        manager.enqueueUniquePeriodicWork(PERIODIC_NAME, ExistingPeriodicWorkPolicy.UPDATE, periodic)
        val immediate = OneTimeWorkRequestBuilder<OwnerPhoneSmsWorker>()
            .setConstraints(constraints)
            .build()
        manager.enqueueUniqueWork(IMMEDIATE_NAME, ExistingWorkPolicy.KEEP, immediate)
    }

    fun stop(context: android.content.Context) {
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(PERIODIC_NAME)
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(IMMEDIATE_NAME)
    }
}
