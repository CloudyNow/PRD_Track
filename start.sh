#!/bin/bash
# PRD 版本控制 Agent 启动脚本
# 双击或在终端运行: ./start.sh

cd "$(dirname "$0")"
echo "🚀 启动 PRD 版本控制 Agent..."
echo "   访问地址: http://localhost:8501"
echo "   按 Ctrl+C 停止"
echo ""
streamlit run app.py --server.port 8501 --server.headless true
