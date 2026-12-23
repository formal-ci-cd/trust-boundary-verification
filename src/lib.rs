//! YAML→型付きIR→有限状態SMVの入口．NuSMVそのものは外部プロセスとして利用する．
// 初学者が条件判定と値の取出しを別々に追えるよう，入れ子のifを許す．
#![allow(clippy::collapsible_if)]
pub mod artifact_name;
pub mod artifact_path;
pub mod cache;
pub mod compiler;
pub mod conditional;
pub mod expansion;
pub mod expression;
pub mod filters;
pub mod ir;
pub mod parser;
mod route_binding;
pub mod setup_cache;
pub mod shell;
pub mod simulation;
pub mod smv;
pub mod trace;
pub mod verification;
