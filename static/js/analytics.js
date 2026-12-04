// Colors follow the site theme (tokens.css + the visitor's team)
        const css = getComputedStyle(document.documentElement);
        const token = (name, fallback) => (css.getPropertyValue(name) || fallback).trim();
        const ACCENT = token('--accent-bar', '#E4002B');
        const MUTED = token('--muted', '#9AA8BA');
        const GRID = 'rgba(244, 247, 250, 0.08)';
        Chart.defaults.color = MUTED;
        Chart.defaults.font.family = token('--font-body', 'system-ui');
        Chart.defaults.borderColor = GRID;

        // Chart configurations
        const chartConfig = {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },   // hover anywhere in the column, not only on the dot
            animation: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? false : { duration: 400 },
            plugins: {
                legend: {
                    display: false,                             // one series per chart: the card title names it
                    position: 'bottom',
                    labels: {
                        usePointStyle: true,
                        padding: 20
                    }
                }
            },
            scales: {
                y: {
                    beginAtZero: true,
                    grid: {
                        color: GRID
                    }
                },
                x: {
                    grid: {
                        color: GRID
                    }
                }
            }
        };

        let charts = {};

        async function loadAnalytics() {
            try {
                // Load all analytics data
                const [
                    accuracyTrends,
                    confidenceAnalysis,
                    teamPerformance,
                    streaks,
                    homeAway
                ] = await Promise.all([
                    fetch('/api/analytics/accuracy-trends?days=30').then(r => r.json()),
                    fetch('/api/analytics/confidence-analysis').then(r => r.json()),
                    fetch('/api/analytics/team-performance?limit=10').then(r => r.json()),
                    fetch('/api/analytics/streaks').then(r => r.json()),
                    fetch('/api/analytics/home-away').then(r => r.json())
                ]);

                // Create stats cards
                createStatsCards(streaks, homeAway);

                // Create charts
                createAccuracyTrendChart(accuracyTrends);
                createConfidenceChart(confidenceAnalysis);
                createTeamPerformanceChart(teamPerformance);

                // Hide loading and show content
                document.getElementById('loading').style.display = 'none';
                document.getElementById('content').style.display = 'block';

            } catch (error) {
                console.error('Error loading analytics:', error);
                document.getElementById('loading').innerHTML = `
                    <div class="error">
                        <h3>Error Loading Analytics</h3>
                        <p>${error.message}</p>
                    </div>
                `;
            }
        }

        function createStatsCards(streaks, homeAway) {
            const statsGrid = document.getElementById('statsGrid');
            
            const currentStreak = streaks.current_streak;
            const pct = (v) => (v === null || v === undefined ? '–' : `${v}%`);  // no graded predictions yet
            const streakText = currentStreak.type === 'correct' ? 'Correct picks in a row' : currentStreak.type === 'incorrect' ? 'Missed picks in a row' : 'No streak yet';
            
            statsGrid.innerHTML = `
                <div class="stat-card">
                    <div class="stat-value">${currentStreak.count}</div>
                    <div class="stat-label">Current Streak</div>
                    <div class="stat-description">${streakText}</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${streaks.longest_correct_streak}</div>
                    <div class="stat-label">Best Streak</div>
                    <div class="stat-description">Longest run of correct picks</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${pct(homeAway.home_predictions.accuracy)}</div>
                    <div class="stat-label">Home Accuracy</div>
                    <div class="stat-description">${homeAway.home_predictions.total} predictions</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${pct(homeAway.away_predictions.accuracy)}</div>
                    <div class="stat-label">Away Accuracy</div>
                    <div class="stat-description">${homeAway.away_predictions.total} predictions</div>
                </div>
            `;
        }

        function createAccuracyTrendChart(data) {
            const ctx = document.getElementById('accuracyTrendChart').getContext('2d');
            
            charts.accuracyTrend = new Chart(ctx, {
                type: 'line',
                data: {
                    labels: data.dates,
                    datasets: [{
                        label: 'Daily Accuracy %',
                        data: data.accuracies,
                        borderColor: ACCENT,
                        backgroundColor: ACCENT,
                        borderWidth: 2,
                        fill: false,
                        tension: 0,
                        pointRadius: 4,
                        pointHoverRadius: 6,
                        pointHitRadius: 12
                    }]
                },
                options: {
                    ...chartConfig,
                    scales: {
                        ...chartConfig.scales,
                        y: {
                            ...chartConfig.scales.y,
                            max: 100,
                            ticks: {
                                callback: function(value) {
                                    return value + '%';
                                }
                            }
                        }
                    }
                }
            });
        }

        function createConfidenceChart(data) {
            const ctx = document.getElementById('confidenceChart').getContext('2d');
            
            charts.confidence = new Chart(ctx, {
                type: 'bar',
                data: {
                    labels: data.confidence_levels,
                    datasets: [{
                        label: 'Accuracy %',
                        data: data.accuracies,
                        backgroundColor: ACCENT,
                        borderWidth: 0,
                        borderRadius: 4,
                        borderSkipped: 'start'
                    }]
                },
                options: {
                    ...chartConfig,
                    scales: {
                        ...chartConfig.scales,
                        y: {
                            ...chartConfig.scales.y,
                            max: 100,
                            ticks: {
                                callback: function(value) {
                                    return value + '%';
                                }
                            }
                        }
                    }
                }
            });
        }

        function createTeamPerformanceChart(data) {
            const ctx = document.getElementById('teamPerformanceChart').getContext('2d');
            
            const teams = data.best_teams.slice(0, 8); // Top 8 teams
            
            charts.teamPerformance = new Chart(ctx, {
                type: 'bar',
                data: {
                    labels: teams.map(t => t.team),   // the whole name: dropping the first word made "York Rangers"
                    datasets: [{
                        label: 'Accuracy %',
                        data: teams.map(t => t.accuracy),
                        backgroundColor: ACCENT,             // one series, one color (dataviz)
                        borderWidth: 0,
                        borderRadius: 4,
                        borderSkipped: 'start',
                    }]
                },
                options: {
                    ...chartConfig,
                    indexAxis: 'y',
                    scales: {
                        x: {
                            beginAtZero: true,
                            max: 100,
                            ticks: {
                                callback: function(value) {
                                    return value + '%';
                                }
                            }
                        }
                    }
                }
            });
        }

        // Load analytics on page load
        document.addEventListener('DOMContentLoaded', loadAnalytics);
