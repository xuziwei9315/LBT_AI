-- 由 tools/ddl.py 自動產生（app/models.py -> PostgreSQL），請勿手動修改
-- 對應 系統架構/ER_資料表_v2.xlsx；bloom_levels 依 ER 寫在程式內，不建表

CREATE TABLE users (
	user_id SERIAL NOT NULL, 
	account VARCHAR(50) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	name VARCHAR(50) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	user_status VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (user_id), 
	UNIQUE (account)
);

CREATE TABLE materials (
	material_id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	material_title VARCHAR(100) NOT NULL, 
	material_type VARCHAR(20) NOT NULL, 
	material_file_url VARCHAR(500) NOT NULL, 
	duration_sec INTEGER, 
	material_uploaded_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (material_id), 
	FOREIGN KEY(user_id) REFERENCES users (user_id)
);

CREATE TABLE tasks (
	task_id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	task_title VARCHAR(100) NOT NULL, 
	description VARCHAR, 
	start_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	end_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	shallow_count SMALLINT NOT NULL, 
	medium_count SMALLINT NOT NULL, 
	deep_count SMALLINT NOT NULL, 
	task_status VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	published_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (task_id), 
	FOREIGN KEY(user_id) REFERENCES users (user_id)
);

CREATE TABLE handouts (
	handout_id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	handout_title VARCHAR(100) NOT NULL, 
	handout_type VARCHAR(20) NOT NULL, 
	handout_file_url VARCHAR(500) NOT NULL, 
	extracted_text VARCHAR, 
	version INTEGER NOT NULL, 
	handout_uploaded_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (handout_id), 
	FOREIGN KEY(user_id) REFERENCES users (user_id), 
	FOREIGN KEY(task_id) REFERENCES tasks (task_id)
);

CREATE TABLE material_progress (
	user_id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	material_id INTEGER NOT NULL, 
	watched_segments JSONB, 
	last_position_sec INTEGER, 
	completed_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (user_id, task_id, material_id), 
	FOREIGN KEY(user_id) REFERENCES users (user_id), 
	FOREIGN KEY(task_id) REFERENCES tasks (task_id), 
	FOREIGN KEY(material_id) REFERENCES materials (material_id)
);

CREATE TABLE task_assignments (
	task_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	assigned_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (task_id, user_id), 
	FOREIGN KEY(task_id) REFERENCES tasks (task_id), 
	FOREIGN KEY(user_id) REFERENCES users (user_id)
);

CREATE TABLE task_criteria (
	task_id INTEGER NOT NULL, 
	level_id SMALLINT NOT NULL, 
	criteria_content VARCHAR NOT NULL, 
	PRIMARY KEY (task_id, level_id), 
	CHECK (level_id BETWEEN 1 AND 6), 
	FOREIGN KEY(task_id) REFERENCES tasks (task_id)
);

CREATE TABLE task_materials (
	task_id INTEGER NOT NULL, 
	material_id INTEGER NOT NULL, 
	PRIMARY KEY (task_id, material_id), 
	FOREIGN KEY(task_id) REFERENCES tasks (task_id), 
	FOREIGN KEY(material_id) REFERENCES materials (material_id)
);

CREATE TABLE handout_evaluations (
	handout_id INTEGER NOT NULL, 
	handout_evaluated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (handout_id), 
	FOREIGN KEY(handout_id) REFERENCES handouts (handout_id)
);

CREATE TABLE teaching_sessions (
	session_id SERIAL NOT NULL, 
	handout_id INTEGER NOT NULL, 
	started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	ended_at TIMESTAMP WITHOUT TIME ZONE, 
	session_status VARCHAR(20) NOT NULL, 
	PRIMARY KEY (session_id), 
	FOREIGN KEY(handout_id) REFERENCES handouts (handout_id)
);

CREATE TABLE handout_eval_items (
	handout_id INTEGER NOT NULL, 
	level_id SMALLINT NOT NULL, 
	handout_score SMALLINT NOT NULL, 
	handout_comment VARCHAR NOT NULL, 
	PRIMARY KEY (handout_id, level_id), 
	CHECK (level_id IN (1, 2, 4)), 
	FOREIGN KEY(handout_id) REFERENCES handout_evaluations (handout_id)
);

CREATE TABLE session_qa (
	qa_id SERIAL NOT NULL, 
	session_id INTEGER NOT NULL, 
	seq INTEGER NOT NULL, 
	difficulty SMALLINT NOT NULL, 
	question_text VARCHAR NOT NULL, 
	answer_text VARCHAR NOT NULL, 
	PRIMARY KEY (qa_id), 
	FOREIGN KEY(session_id) REFERENCES teaching_sessions (session_id)
);

CREATE TABLE teaching_evaluations (
	eval_id SERIAL NOT NULL, 
	session_id INTEGER NOT NULL, 
	ai_evaluated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (eval_id), 
	UNIQUE (session_id), 
	FOREIGN KEY(session_id) REFERENCES teaching_sessions (session_id)
);

CREATE TABLE transcripts (
	transcript_id SERIAL NOT NULL, 
	session_id INTEGER NOT NULL, 
	full_text VARCHAR NOT NULL, 
	segments JSONB NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (transcript_id), 
	UNIQUE (session_id), 
	FOREIGN KEY(session_id) REFERENCES teaching_sessions (session_id)
);

CREATE TABLE evaluation_items (
	eval_id INTEGER NOT NULL, 
	level_id SMALLINT NOT NULL, 
	ai_score SMALLINT NOT NULL, 
	ai_comment VARCHAR NOT NULL, 
	PRIMARY KEY (eval_id, level_id), 
	CHECK (level_id BETWEEN 1 AND 6), 
	FOREIGN KEY(eval_id) REFERENCES teaching_evaluations (eval_id)
);

CREATE TABLE evaluation_summaries (
	summary_id SERIAL NOT NULL, 
	eval_id INTEGER NOT NULL, 
	level_id SMALLINT NOT NULL, 
	summary_text VARCHAR NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (summary_id), 
	FOREIGN KEY(eval_id) REFERENCES teaching_evaluations (eval_id)
);

CREATE TABLE teacher_reviews (
	eval_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	reviewed_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (eval_id), 
	FOREIGN KEY(eval_id) REFERENCES teaching_evaluations (eval_id), 
	FOREIGN KEY(user_id) REFERENCES users (user_id)
);

CREATE TABLE teacher_review_items (
	eval_id INTEGER NOT NULL, 
	level_id SMALLINT NOT NULL, 
	teacher_score SMALLINT NOT NULL, 
	teacher_comment VARCHAR, 
	PRIMARY KEY (eval_id, level_id), 
	CHECK (level_id BETWEEN 1 AND 6), 
	FOREIGN KEY(eval_id) REFERENCES teacher_reviews (eval_id)
);

