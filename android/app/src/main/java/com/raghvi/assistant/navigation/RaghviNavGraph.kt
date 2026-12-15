package com.raghvi.assistant.navigation

import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.ui.backendstatus.BackendStatusScreen
import com.raghvi.assistant.ui.chat.ChatScreen
import com.raghvi.assistant.ui.forgotpassword.ForgotPasswordScreen
import com.raghvi.assistant.ui.integrations.IntegrationsScreen
import com.raghvi.assistant.ui.login.LoginScreen
import com.raghvi.assistant.ui.meetings.MeetingsScreen
import com.raghvi.assistant.ui.memories.MemoriesScreen
import com.raghvi.assistant.ui.privacy.PrivacyScreen
import com.raghvi.assistant.ui.register.RegisterScreen
import com.raghvi.assistant.ui.splash.SplashScreen
import com.raghvi.assistant.ui.subscription.PaywallScreen
import com.raghvi.assistant.ui.tasks.TasksScreen
import com.raghvi.assistant.ui.welcome.WelcomeScreen

object RaghviDestinations {
    const val SPLASH = "splash"
    const val LOGIN = "login"
    const val REGISTER = "register"
    const val FORGOT_PASSWORD = "forgot_password"
    const val WELCOME = "welcome"
    const val BACKEND_STATUS = "backend_status"
    const val CHAT = "chat"
    const val MEETINGS = "meetings"
    const val MEMORIES = "memories"
    const val TASKS = "tasks"
    const val PRIVACY = "privacy"
    const val INTEGRATIONS = "integrations"
    const val PAYWALL = "paywall"
}

@Composable
fun RaghviNavGraph(modifier: Modifier = Modifier) {
    val navController = rememberNavController()
    val context = LocalContext.current
    val mainHandler = remember { Handler(Looper.getMainLooper()) }

    ApiClient.initialize(context.applicationContext)

    DisposableEffect(navController) {
        ApiClient.onAuthenticationRequired = {
            mainHandler.post {
                navController.navigate(RaghviDestinations.LOGIN) {
                    popUpTo(navController.graph.id) { inclusive = true }
                }
            }
        }
        onDispose {
            ApiClient.onAuthenticationRequired = null
        }
    }

    NavHost(
        navController = navController,
        startDestination = RaghviDestinations.SPLASH,
        modifier = modifier
    ) {
        composable(RaghviDestinations.SPLASH) {
            SplashScreen(
                onTimeout = {
                    val destination = if (ApiClient.tokens().hasRefreshToken()) {
                        RaghviDestinations.CHAT
                    } else {
                        RaghviDestinations.LOGIN
                    }
                    navController.navigate(destination) {
                        popUpTo(RaghviDestinations.SPLASH) { inclusive = true }
                    }
                }
            )
        }

        composable(RaghviDestinations.LOGIN) {
            LoginScreen(
                onLoginSuccess = {
                    navController.navigate(RaghviDestinations.CHAT) {
                        popUpTo(RaghviDestinations.LOGIN) { inclusive = true }
                    }
                },
                onNavigateToRegister = {
                    navController.navigate(RaghviDestinations.REGISTER)
                },
                onNavigateToForgotPassword = {
                    navController.navigate(RaghviDestinations.FORGOT_PASSWORD)
                }
            )
        }

        composable(RaghviDestinations.FORGOT_PASSWORD) {
            ForgotPasswordScreen(
                onResetComplete = { navController.popBackStack() },
                onNavigateBack = { navController.popBackStack() }
            )
        }

        composable(RaghviDestinations.REGISTER) {
            RegisterScreen(
                onRegisterSuccess = {
                    navController.navigate(RaghviDestinations.CHAT) {
                        popUpTo(RaghviDestinations.REGISTER) { inclusive = true }
                    }
                },
                onNavigateToLogin = {
                    navController.popBackStack()
                }
            )
        }

        composable(RaghviDestinations.WELCOME) {
            WelcomeScreen(
                onContinue = { navController.navigate(RaghviDestinations.CHAT) }
            )
        }

        composable(RaghviDestinations.BACKEND_STATUS) {
            BackendStatusScreen()
        }

        fun navigateToTab(destination: String) {
            navController.navigate(destination) {
                popUpTo(RaghviDestinations.CHAT) {
                    saveState = true
                }
                launchSingleTop = true
                restoreState = true
            }
        }

        composable(RaghviDestinations.CHAT) {
            ChatScreen(
                onNavigateToMeetings = { navigateToTab(RaghviDestinations.MEETINGS) },
                onNavigateToMemories = { navigateToTab(RaghviDestinations.MEMORIES) },
                onNavigateToTasks = { navigateToTab(RaghviDestinations.TASKS) },
                onNavigateToPrivacy = { navigateToTab(RaghviDestinations.PRIVACY) },
                onNavigateToPaywall = { navController.navigate(RaghviDestinations.PAYWALL) },
                onLogout = {
                    ApiClient.tokens().clearTokens()
                    navController.navigate(RaghviDestinations.LOGIN) {
                        popUpTo(navController.graph.id) { inclusive = true }
                    }
                }
            )
        }

        composable(RaghviDestinations.MEETINGS) {
            MeetingsScreen(
                onNavigateBack = { navController.popBackStack() },
                onNavigateToTab = { destination -> navigateToTab(destination) }
            )
        }

        composable(RaghviDestinations.MEMORIES) {
            MemoriesScreen(
                onNavigateBack = { navController.popBackStack() },
                onNavigateToTab = { destination -> navigateToTab(destination) }
            )
        }

        composable(RaghviDestinations.TASKS) {
            TasksScreen(
                onNavigateBack = { navController.popBackStack() },
                onNavigateToTab = { destination -> navigateToTab(destination) }
            )
        }

        composable(RaghviDestinations.PRIVACY) {
            PrivacyScreen(
                onNavigateBack = { navController.popBackStack() },
                onNavigateToTab = { destination -> navigateToTab(destination) },
                onNavigateToIntegrations = {
                    navController.navigate(RaghviDestinations.INTEGRATIONS)
                },
                onAccountDeleted = {
                    navController.navigate(RaghviDestinations.LOGIN) {
                        popUpTo(navController.graph.id) { inclusive = true }
                    }
                }
            )
        }

        composable(RaghviDestinations.INTEGRATIONS) {
            IntegrationsScreen(onNavigateBack = { navController.popBackStack() })
        }

        composable(RaghviDestinations.PAYWALL) {
            PaywallScreen(onNavigateBack = { navController.popBackStack() })
        }
    }
}
